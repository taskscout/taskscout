# Mixed request example

For “I paid that bill. Remind me to buy stamps for the card. Please draft the note,” use these steps.

1. Call `find_open` for “Pay electricity bill” and complete the verified match using its UUID. Use `find_closed` only for undo.
2. Call `add` with `{"title":"Buy stamps"}`. Save the new stamp UUID from the successful result.
3. Look up “Mail thank-you card” with `find_open`. With both verified UUIDs in hand, call `link_dependency` with the card UUID as `uuid` and the stamp UUID as `prerequisite_uuid`. Never pass a placeholder UUID.
4. Use the three tool confirmations as bullets. For these task titles the result would be:

   - Completed and synced *Pay electricity bill*.
   - Added and synced *Buy stamps*.
   - *Mail thank-you card* — depends on: *Buy stamps*.

   If you have only the completion and add confirmations, the dependency step is still pending. Draft the note below the verified confirmations.
