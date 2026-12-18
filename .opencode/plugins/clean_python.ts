// .opencode2/plugins/clean_python.ts
//
// OpenCode Plugin: Validated Python File Writer.
// Delegates quality checks to clean_py with robust workspace and venv resolution.

import { Plugin } from "@opencode-ai/plugin";
import { execFile } from "node:child_process";
import * as crypto from "node:crypto";
import * as fs from "node:fs/promises";
import * as path from "node:path";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);

const MAX_VALIDATION_ATTEMPTS = 10;
const OUTPUT_LIMIT = 500_000;
const MAX_TRACKER_SIZE = 1000;

const retryTracker = new Map<string, { count: number }>();

class SecurityError extends Error {
    constructor(message: string) {
        super(message);
        this.name = "SecurityError";
    }
}

class InfrastructureError extends Error {
    constructor(message: string) {
        super(message);
        this.name = "InfrastructureError";
    }
}

function truncateOutput(text: string, limit: number = OUTPUT_LIMIT): string {
    if (!text || text.length <= limit) return text;
    const truncatedNotice = `\n... [TRUNCATED ${text.length - limit} characters]`;
    return text.slice(0, limit - truncatedNotice.length) + truncatedNotice;
}

function sanitizeEnvironment(env: NodeJS.ProcessEnv): Record<string, string> {
    const cleanEnv: Record<string, string> = {};
    for (const [key, value] of Object.entries(env)) {
        if (value !== undefined) {
            cleanEnv[key] = value;
        }
    }
    return cleanEnv;
}

async function findWorkspaceRoot(startPath: string): Promise<string> {
    let curr = path.resolve(startPath);
    while (true) {
        try {
            await fs.access(path.join(curr, "pyproject.toml"));
            return curr;
        } catch {}
        try {
            await fs.access(path.join(curr, ".git"));
            return curr;
        } catch {}
        const parent = path.dirname(curr);
        if (parent === curr) break;
        curr = parent;
    }
    return path.resolve(startPath);
}

function validateWorkspaceBounds(resolvedPath: string, effectiveWorkspace: string): void {
    const rel = path.relative(effectiveWorkspace, resolvedPath);
    if (rel.startsWith("..") || path.isAbsolute(rel)) {
        throw new SecurityError(`Access denied: '${resolvedPath}' is outside the authorized workspace: '${effectiveWorkspace}'.`);
    }
    const normalizedRel = rel.replace(/\\/g, "/");
    if (normalizedRel === ".git" || normalizedRel.startsWith(".git/")) {
        throw new SecurityError("Access denied: Writing into '.git' is strictly forbidden.");
    }
}

async function findVenvInDirectory(dirPath: string): Promise<{ pythonBin: string; venvDir: string } | null> {
    const candidates = [".venv", "venv", "env"];
    for (const cand of candidates) {
        const venvPath = path.join(dirPath, cand);
        const pythonBin = path.join(venvPath, "bin", "python");
        try {
            await fs.access(pythonBin, fs.constants.X_OK);
            return { pythonBin, venvDir: venvPath };
        } catch {}
    }
    return null;
}

async function getPythonEnvironment(
    targetFilePath: string,
    workspaceDir: string
): Promise<{ pythonBin: string; venvDir: string | null }> {
    let currentDir = path.dirname(targetFilePath);
    while (true) {
        const found = await findVenvInDirectory(currentDir);
        if (found) return found;

        if (currentDir === workspaceDir || currentDir === path.dirname(currentDir)) {
            break;
        }
        currentDir = path.dirname(currentDir);
    }

    const wsFound = await findVenvInDirectory(workspaceDir);
    if (wsFound) return wsFound;

    try {
        const { stdout } = await execFileAsync("which", ["uv"]);
        const uvBin = stdout.trim();
        if (uvBin) {
            const venvPath = path.join(workspaceDir, ".venv");
            const pythonBin = path.join(venvPath, "bin", "python");
            try {
                await fs.access(pythonBin, fs.constants.X_OK);
                return { pythonBin, venvDir: venvPath };
            } catch {}
        }
    } catch {}

    try {
        const { stdout } = await execFileAsync("which", ["python3"]);
        const pythonBin = stdout.trim();
        if (pythonBin) return { pythonBin, venvDir: null };
    } catch {}

    try {
        const { stdout } = await execFileAsync("which", ["python"]);
        const pythonBin = stdout.trim();
        if (pythonBin) return { pythonBin, venvDir: null };
    } catch {}

    throw new InfrastructureError("No valid Python interpreter found in virtual environments or PATH.");
}

function buildSubprocessEnv(venvDir: string | null, workspaceDir: string): Record<string, string> {
    const baseEnv = sanitizeEnvironment(process.env);
    const pythonPathParts = [workspaceDir];
    const cleanPyDir = path.join(workspaceDir, "tools", "clean_py");
    pythonPathParts.push(cleanPyDir);
    if (baseEnv.PYTHONPATH) {
        pythonPathParts.push(baseEnv.PYTHONPATH);
    }
    const pythonPath = pythonPathParts.join(":");

    if (venvDir) {
        const venvBin = path.join(venvDir, "bin");
        return {
            ...baseEnv,
            VIRTUAL_ENV: venvDir,
            PATH: `${venvBin}:${baseEnv.PATH || ""}`,
            PYTHONPATH: pythonPath,
            PYTHONUNBUFFERED: "1",
            PYTHONDONTWRITEBYTECODE: "1",
        };
    }
    return {
        ...baseEnv,
        PYTHONPATH: pythonPath,
        PYTHONUNBUFFERED: "1",
        PYTHONDONTWRITEBYTECODE: "1",
    };
}

async function runCleanPy(
    pythonBin: string,
    targetFilePath: string,
    displayPath: string,
    workspaceDir: string,
    subprocessEnv: Record<string, string>
): Promise<string[]> {
    const errors: string[] = [];

    const hasGuardrail = await fs
        .access(path.join(workspaceDir, "guard", "guardrail.py"))
        .then(() => true)
        .catch(() => false);

    const execArgs = hasGuardrail
        ? ["-m", "guard.guardrail", targetFilePath]
        : [
              "-m",
              "clean_py.verify",
              "--file",
              targetFilePath,
              "--display-path",
              displayPath,
              "--workspace",
              workspaceDir,
          ];

    try {
        await execFileAsync(
            pythonBin,
            execArgs,
            {
                cwd: workspaceDir,
                env: subprocessEnv,
                timeout: 180_000,
                maxBuffer: 20 * 1024 * 1024,
            }
        );
    } catch (err: any) {
        const rawStdout = typeof err.stdout === "string" ? err.stdout : err.stdout ? String(err.stdout) : "";
        const rawStderr = typeof err.stderr === "string" ? err.stderr : err.stderr ? String(err.stderr) : "";

        const stdout = truncateOutput(rawStdout.trim());
        const stderr = truncateOutput(rawStderr.trim());

        const combinedOutput = [stdout, stderr].filter(Boolean).join("\n");

        if (combinedOutput) {
            errors.push(combinedOutput);
        } else if (err.message) {
            errors.push(err.message);
        } else {
            errors.push("Unknown validation failure occurred during guardrail execution.");
        }
    }

    return errors;
}

export default Plugin.define({
    id: "clean-python",
    setup: async (ctx) => {
        console.log("[Plugin] clean-python OpenCode v2 plugin initialized");

        await ctx.tool.transform((tools) => {
            tools.add({
                name: "clean_python",
                description:
                    "Deterministically verifies Python code against strict quality constraints (Ruff, Pyright, Radon CC < 6, AST anti-slop, Kill-Tries nesting depth <= 3, 100% Pydantic compliance) by delegating to the `clean_py` package, before atomically writing to disk. Python 3.14 PEP 695 `type Foo = Bar` syntax MUST be used for type aliases (Ruff rule UP040 rejects `from typing import TypeAlias` / `TypeAlias`). Enforces secure writes inside the workspace.",
                input: {
                    type: "object",
                    properties: {
                        file_path: {
                            type: "string",
                            description: "Target path (relative or absolute) inside the workspace, e.g., 'src2/models/user.py'",
                        },
                        pydantic_architecture_plan: {
                            type: "string",
                            description: "Workflow explanation proving architecture safety & constraint adherence (e.g. Pydantic models, PEP 695 type aliases `type Foo = Bar`, CC < 6, Kill-Tries nesting depth <= 3).",
                        },
                        code_payload: {
                            type: "string",
                            description: "Complete Python source code to verify and save.",
                        },
                    },
                    required: ["file_path", "pydantic_architecture_plan", "code_payload"],
                    additionalProperties: false,
                },
                options: { codemode: false },
                execute: async (args: { file_path: string; pydantic_architecture_plan: string; code_payload: string }) => {
                    try {
                        if (!args.file_path || typeof args.file_path !== "string" || !args.file_path.trim()) {
                            return { content: "VALIDATION ERROR: Parameter 'file_path' must be a non-empty string." };
                        }

                        if (!args.code_payload || typeof args.code_payload !== "string" || !args.code_payload.trim()) {
                            return { content: "VALIDATION ERROR: Parameter 'code_payload' must be a non-empty string." };
                        }

                        if (!args.pydantic_architecture_plan || typeof args.pydantic_architecture_plan !== "string") {
                            return { content: "VALIDATION ERROR: Parameter 'pydantic_architecture_plan' is required to document architecture and constraint compliance." };
                        }

                        const workspaceBase = process.env.PWD || process.cwd();
                        const initialPath = path.isAbsolute(args.file_path)
                            ? path.normalize(args.file_path)
                            : path.resolve(workspaceBase, args.file_path);

                        const effectiveWorkspace = await findWorkspaceRoot(path.dirname(initialPath));

                        const absoluteTargetPath = path.isAbsolute(args.file_path)
                            ? path.normalize(args.file_path)
                            : path.resolve(effectiveWorkspace, args.file_path);

                        validateWorkspaceBounds(absoluteTargetPath, effectiveWorkspace);

                        if (!absoluteTargetPath.endsWith(".py")) {
                            return { content: `VALIDATION ERROR: File '${args.file_path}' must have a .py extension.` };
                        }

                        const targetDir = path.dirname(absoluteTargetPath);
                        await fs.mkdir(targetDir, { recursive: true, mode: 0o755 });

                        const displayPath = path.relative(effectiveWorkspace, absoluteTargetPath);

                        if (process.env.DISABLE_CLEAN_PYTHON === "1" || process.env.DISABLE_CLEAN_PYTHON === "true") {
                            await fs.writeFile(absoluteTargetPath, args.code_payload, "utf-8");
                            retryTracker.delete(absoluteTargetPath);
                            return { content: `[BYPASS ACTIVE] Code written directly to '${displayPath}' without linter checks (DISABLE_CLEAN_PYTHON=true).` };
                        }

                        if (retryTracker.size > MAX_TRACKER_SIZE) {
                            const oldestKey = retryTracker.keys().next().value;
                            if (oldestKey) retryTracker.delete(oldestKey);
                        }

                        try {
                            const stat = await fs.lstat(absoluteTargetPath);
                            if (stat.isSymbolicLink() || stat.isDirectory()) {
                                return { content: "SECURITY VIOLATION: Target file must not be a symlink or directory." };
                            }
                        } catch (err: any) {
                            if (err.code !== "ENOENT") return { content: `INFRASTRUCTURE ERROR: Unable to stat target file: ${err.message}` };
                        }

                        const { pythonBin, venvDir } = await getPythonEnvironment(absoluteTargetPath, effectiveWorkspace);
                        const subprocessEnv = buildSubprocessEnv(venvDir, effectiveWorkspace);

                        const tempFileName = `.tmp-${crypto.randomUUID()}-${path.basename(absoluteTargetPath)}`;
                        const tempFilePath = path.join(targetDir, tempFileName);
                        let tempFileCreated = false;

                        try {
                            const handle = await fs.open(tempFilePath, "wx", 0o600);
                            tempFileCreated = true;
                            await handle.writeFile(args.code_payload, "utf-8");
                            await handle.close();

                            const validationErrors = await runCleanPy(
                                pythonBin,
                                tempFilePath,
                                displayPath,
                                effectiveWorkspace,
                                subprocessEnv
                            );

                            if (validationErrors.length > 0) {
                                const activeCount = (retryTracker.get(absoluteTargetPath)?.count || 0) + 1;
                                const cleanErrors = validationErrors.filter((e) => Boolean(e && e.trim())).join("\n\n");

                                if (activeCount >= MAX_VALIDATION_ATTEMPTS) {
                                    retryTracker.delete(absoluteTargetPath);
                                    return {
                                        content: [
                                            `[FATAL QUALITY FAILURE] Could not satisfy quality constraints for '${displayPath}' after ${MAX_VALIDATION_ATTEMPTS} attempts.`,
                                            "Action: Fix errors manually, refine prompt/model, or set DISABLE_CLEAN_PYTHON=true to bypass.",
                                            "Note: In Python 3.14, use PEP 695 `type Foo = Bar` for type aliases (Ruff rule UP040 rejects TypeAlias).",
                                            "---",
                                            cleanErrors,
                                        ].join("\n"),
                                    };
                                }

                                retryTracker.set(absoluteTargetPath, { count: activeCount });

                                return {
                                    content: [
                                        "VALIDATION FAILED. Do not apologize. Do not output conversational text.",
                                        `Fix the specific errors below and invoke the tool again. (Attempt ${activeCount}/${MAX_VALIDATION_ATTEMPTS})`,
                                        "Note: In Python 3.14, use PEP 695 `type Foo = Bar` for type aliases (Ruff rule UP040 rejects TypeAlias).",
                                        "---",
                                        cleanErrors,
                                    ].join("\n"),
                                };
                            }

                            await fs.rename(tempFilePath, absoluteTargetPath);
                            retryTracker.delete(absoluteTargetPath);

                            return {
                                content: `SUCCESS: Code passed clean_py quality constraints (Ruff, Pyright, Radon CC < 6, AST anti-slop, Kill-Tries nesting <= 3, 100% Pydantic compliance). Saved to '${displayPath}'.`,
                            };

                        } finally {
                            if (tempFileCreated) {
                                await fs.unlink(tempFilePath).catch(() => { });
                            }
                        }
                    } catch (error: any) {
                        if (error instanceof SecurityError) return { content: `SECURITY VIOLATION: ${error.message}` };
                        if (error instanceof InfrastructureError) return { content: `INFRASTRUCTURE ERROR: ${error.message}` };
                        return { content: `FATAL ERROR: ${error?.message ?? String(error)}` };
                    }
                },
            });
        });
    },
});
