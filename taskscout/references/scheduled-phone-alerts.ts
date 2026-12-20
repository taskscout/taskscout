import { Plugin } from "@opencode/plugin"

const marker = "[notify-phone]"

export default Plugin.define({
  id: "scheduled-phone-alerts",
  async setup(ctx) {
    await ctx.session.hook("experimental.idle", async ({ sessionID, background }) => {
      if (background.some(job => job.kind === "subagent" && job.sessionID === sessionID)) return

      try {
        const messages = await ctx.session.context({ sessionID })
        const request = messages.findLast(message =>
          message.type === "user" ||
          (message.type === "synthetic" && message.metadata?.source === "automation")
        )
        if (request?.type !== "synthetic" || request.metadata?.source !== "automation") return
        if (request.text.trimEnd().split(/\r?\n/).at(-1)?.trim() !== marker) return

        const notificationID = "scheduled:" + sessionID + ":" + request.id
        if (await ctx.storage.get(notificationID)) return

        const automation = request.metadata.automation
        const title = typeof automation?.name === "string" ? automation.name : "Scheduled task"
        await ctx.experimental.push.send({
          id: notificationID,
          sessionID,
          title,
          body: "Your scheduled run has finished. Tap to open the result.",
          attention: true,
        })
        await ctx.storage.set(notificationID, true)
      } catch (error) {
        console.warn("[scheduled-phone-alerts] Could not notify:", error)
      }
    })
  },
})
