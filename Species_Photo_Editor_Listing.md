# Species Photo Editor

Choose which photographs appear on your species identification cards. Compare the current gallery with research-grade iNaturalist observations, then add, replace, reorder or remove individual photographs.

## Compatible decks

The editor supports the animal, plant and fungus decks by Anki user Bjoe. The original Ultimate Birds deck is not natively compatible.

- **iNaturalist ID** must contain a positive numeric taxon ID.
- **Images** must use the Species gallery format: one image, a URL-encoded credit and a licence code separated by `|`, with entries separated by `;;`.
- The card templates must render this gallery format. An empty Images field is supported.

If you want to use this addon with the **Ultimate Birds** deck, follow the one-time setup below.

## Using the editor

In Anki Desktop, open a card in Review or Browser Preview and press **Ctrl+Alt+P**. You can also choose **Tools → Species Photo Editor → Manage photographs** or simply right click the photograph and choose **Replace photograph**.

1. Select a current photograph in the upper gallery.
2. Browse alternatives below. Scroll down to load more. Double-click a photograph to inspect the full size image in a browser window. 
3. Choose **Replace selected photo** or **Add selected candidate**.
4. To remove a photograph choose **Delete selected photo**.
5. Choose **Save changes** to update the note.

For a quick replacement, right-click a photograph on the card and choose **Replace with top-ranked photo**. This saves immediately and blacklists the replaced iNaturalist photograph.

## Filters and image sizes

Use **Tools → Species Photo Editor → Photo settings** to choose display sizes and which life stages, vitality annotations and types of evidence to include. Keep **Unspecified** checked to include observations missing that annotation. The defaults exclude annotated immature stages, dead organisms and indirect evidence such as tracks or fur.

**Both** includes Male, Female and observations with unknown sex. **Male** and **Female** require a corresponding annotation; the animal's sex is often not annotated by iNaturalist users, consequently, the **Male** and **Female** sections often have few entries.

The size label refers to the image used on the card. Alternative megapixel counts are estimates. Existing photographs use measured dimensions where available.

## One-time setup for Ultimate Birds

This addon does not work natively with the **Ultimate Birds** deck as it uses a different format to the rest of the decks. If you wish to do so, I have provided a setup script and instructions to convert your deck into a compatible format.

1. First, export a collection backup with media and scheduling.
2. In Anki Desktop, open **Tools → Manage Note Types → Birds → Fields**. Add a field named exactly `iNaturalist ID`. (Fields can be in any order).
3. Open **Tools → Add-ons**, select **Species Photo Editor**, and click **View Files**. Open the bundled `prepare_birds.py` in a text editor and copy the entire script. Close the dialogs and return to the deck list.
4. Open Anki’s [Debug Console](https://docs.ankiweb.net/misc.html#debug-console) with **Ctrl+Shift+;** or **Cmd+Shift+;** on Mac. Paste into the upper pane and press **Ctrl+Enter** or **Cmd+Return**.

The script should take around 10 minutes to complete. It converts the original image wrappers to the common gallery format, retaining the existing photographs, captions and credits. It adapts the Birds card templates to render the new format while retaining their existing layout and scripts. It fills blank iNaturalist IDs using unique, active, exact scientific-name matches within birds. Existing IDs, the note type, other fields, tags and scheduling are preserved.

Unsupported galleries are left unchanged and reported. Search for `note:Birds "iNaturalist ID:"` in Browse to find birds with no match. Enter the correct taxon ID manually if the scientific name differs on iNaturalist. If interrupted, run the script again; completed conversions and existing IDs are not overwritten.

Adding a field and changing templates will prompt a [one-way sync](https://docs.ankiweb.net/syncing.html); check that the cards are correct before uploading the updated collection from your computer.

## Requirements and data

The editor runs in Anki Desktop with Qt 6. It requires an internet connection for searches and remote photographs. Searches send taxon IDs and observation filters to iNaturalist. The optional Birds setup script retrieves avian taxonomy information and may search scientific names. Photo previews are requested from the image hosts. The add-on stores remote image links in the note, so photographs may become unavailable if removed at the source.

The blacklist is local to your computer and shared across profiles by taxon ID. Anki Undo restores the note but does not reverse blacklist changes. Clear the current species’ blacklist in Photo settings.

## Acknowledgements

The image-selection workflow follows [anki-animals](https://github.com/Bjoe60/anki-animals). The add-on is independent of the original shared decks.
