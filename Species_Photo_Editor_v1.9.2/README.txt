Species Photo Editor 1.9.2 for Anki Desktop (Qt 6)

Install from file in Tools > Add-ons, then restart Anki. Use Ctrl+Alt+P in Review or Browser Preview, or Tools > Species Photo Editor > Manage photographs. The editor requires a numeric iNaturalist ID and a compatible Images field (one image per entry, entries separated by ;;).

The upper gallery always shows your existing images. Alternatives come only from research-grade iNaturalist observations. Both includes observations with unknown sex. Male or Female requires a matching annotation, iNaturalist users often do not include sex annotation so these filters often remove most photographs. Double-click a candidate to inspect the original. Scroll to load up to ten more images. Retry loading continues after the search limit or a request failure.

Tools > Species Photo Editor > Photo settings controls the filters. Tick the values to include in each group and click Save. Unspecified includes records missing that annotation. Changes apply when you next open the editor. The right-click top-ranked action uses iNaturalist, all sexes and your configured filters.

Add, replace, reorder or delete photos and click Save changes to commit. Cancel discards staged edits. The editor stores remote references in Images. The local blacklist is shared across display sizes and stored at ~/.anki-species-photos/state.sqlite3. Anki Undo does not undo blacklist changes. Clear the current taxon's blacklist in Photo settings.

Recover blacklisted images: open the editor for a species and click Recover blacklisted images below the current gallery. Select one or more photos and choose Restore selected to append them at the selected display size, or Remove from blacklist only to make them eligible as alternatives again. Save changes commits both the note and blacklist edits; Cancel or Undo last edit discards staged changes. Only the existing taxon and photo IDs are stored, not image files or archived metadata. The recovery window retrieves current photo URLs, credits and licences from iNaturalist's curated taxon photos and research-grade observations, matching exact photo IDs. Search more continues the bounded lookup. Missing, inaccessible or no-longer-eligible photos cannot always be recovered.

Current gallery and iNaturalist previews download concurrently. Each thumbnail appears in its ranked position when ready.


Ultimate Birds: Add an iNaturalist ID field to the original Birds note type. Use Tools > Add-ons, select Species Photo Editor, and click View Files. Open the bundled prepare_birds.py and follow the one-time setup instructions on the add-on listing. The script is optional and is never run at add-on startup. Back up your collection before running it.
