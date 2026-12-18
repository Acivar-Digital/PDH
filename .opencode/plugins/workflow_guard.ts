import { Plugin } from "@opencode-ai/plugin";

export default Plugin.define({
  id: "workflow-guard",
  setup: async (ctx) => {
    console.log("[Plugin] workflow-guard initialized for council");

    // Intercept agent tool executions for Python edits to enforce compliance reminders
    await ctx.session.hook("context", async (event) => {
      try {
        const guardReminder = `MANDATORY FIRST-PASS RULES (see skill coding): Radon CC <= 5, nesting depth <= 3, model_config = ConfigDict(extra="forbid"), Python 3.14 PEP 695 \`type Foo = Bar\`, zero Any, no silent empty-shell returns in except blocks.`;
        if (Array.isArray(event.system)) {
          event.system.push({
            type: "text",
            text: guardReminder,
          });
        }

        // Ground Python edit tools with compliance rules
        if (event.tools) {
          for (const toolName of ["patch_file", "replace_function", "clean_python", "edit", "write"]) {
            if (event.tools[toolName]) {
              const baseDesc = event.tools[toolName].description || "";
              if (!baseDesc.includes("MANDATORY FIRST-PASS RULES")) {
                event.tools[toolName].description = `${baseDesc}\n${guardReminder}`;
              }
            }
          }
        }
      } catch (err) {
        console.error("[Plugin] workflow-guard context hook error:", err);
      }
    });
  },
});
