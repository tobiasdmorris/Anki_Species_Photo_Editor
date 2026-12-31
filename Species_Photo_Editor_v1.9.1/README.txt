Species Photo Editor 1.9.0 for Anki Desktop (Qt 6)

Install from file in Tools > Add-ons, then restart Anki. Use Ctrl+Alt+P in Review or Browser Preview, or Tools > Species Photo Editor > Manage photographs. The editor requires a numeric iNaturalist ID and a compatible Images field (one image per entry, entries separated by ;;).

The upper gallery always shows your existing images. Alternatives come only from research-grade iNaturalist observations. Both includes observations with unknown sex. Male or Female requires a matching annotation. Metadata describes observations and may not apply to every photograph. Changing the sex filter retains staged edits. Double-click a candidate to inspect the original. Scroll to load up to ten more images. Retry loading continues after the search limit or a request failure.

Tools > Species Photo Editor > Photo settings controls the filters. Tick the values to include in each group and click Save. Unspecified includes records missing that annotation. The editor preserves v1.7 filter choices on upgrade. Changes apply when you next open the editor. The right-click top-ranked action uses iNaturalist, all sexes and your configured filters.

Add, replace, reorder or delete photos and click Save changes to commit. Cancel discards staged edits. The editor stores remote references in Images. The local blacklist is shared across display sizes and stored at ~/.anki-animal-photos/state.sqlite3. Anki Undo does not undo blacklist changes. Clear the current taxon's blacklist in Photo settings.

Current gallery and iNaturalist previews download concurrently. Each thumbnail appears in its ranked position when ready. Scrolling stays enabled during loading.

Both galleries show the photographer and the card display size followed by megapixels. The current gallery uses measured dimensions when available and otherwise estimates from metadata. Alternative MP values are estimates. Size unknown means usable dimensions were unavailable. Add and Replace both use the variant shown for the selected position. Add appends the image. Original pixel area still determines size ranking.


Ultimate Birds: Add an iNaturalist ID field to the original Birds note type. Use Tools > Add-ons, select Species Photo Editor, and click View Files. Open the bundled prepare_birds.py and follow the one-time setup instructions on the add-on listing. The script is optional and is never run at add-on startup. Back up your collection before running it.
