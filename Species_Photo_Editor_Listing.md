# Species Photo Editor

Choose which photographs appear on your species identification cards. Compare the current gallery with research-grade iNaturalist observations, then add, replace, reorder or remove individual photographs.

## Compatible decks

The editor supports [**The Animal Deck**](https://ankiweb.net/shared/info/934600214), [**The Plant Deck**](https://ankiweb.net/shared/info/1824327532) and [**The Fungus Deck**](https://ankiweb.net/shared/info/380167559) by Anki user Bjoe. The original [**Ultimate Birds**](https://ankiweb.net/shared/info/331539617) deck is not natively compatible.

- **iNaturalist ID** must contain a positive numeric taxon ID.
- **Images** must use the Species gallery format: one image, a URL-encoded credit and a licence code separated by `|`, with entries separated by `;;`.
- The card templates must render this gallery format. An empty Images field is supported.

If you want to use this addon with the **Ultimate Birds** deck, follow the one-time setup below.

## Using the editor

1. In Anki Desktop, open a card in Review or Browser Preview and press **Ctrl+Alt+P**. You can also choose **Tools → Species Photo Editor → Manage photographs** or simply right click the photograph and choose **Replace photograph**. Select a current photograph in the upper gallery.
2. Browse the alternatives in the lower gallery. Double-click a photograph to inspect the full size image in a browser window. 
![Open](https://github.com/tobiasdmorris/Anki_Species_Photo_Editor/blob/main/GIFs/1_Open.gif?raw=true)

3. Scroll down to load more. Choose **Replace selected photo** to swap out an alternative. 
![Replace](https://github.com/tobiasdmorris/Anki_Species_Photo_Editor/blob/main/GIFs/2_Replace.gif?raw=true)

4. To remove a photograph from the current gallery, select it and choose **Delete selected photo**.
![Delete](https://github.com/tobiasdmorris/Anki_Species_Photo_Editor/blob/main/GIFs/3_Delete.gif?raw=true)

5. To add a new alternative to your current gallery choose **Add selected candidate**.
![Add](https://github.com/tobiasdmorris/Anki_Species_Photo_Editor/blob/main/GIFs/4_Add.gif?raw=true)

6. Choose **Save changes** to apply your edits and update the note.
![Save](https://github.com/tobiasdmorris/Anki_Species_Photo_Editor/blob/main/GIFs/5_Save.gif?raw=true)

For a quick replacement, right-click a photograph on the card and choose **Replace with top-ranked photo**. This saves immediately and blacklists the replaced iNaturalist photograph.

## Filters and image sizes

Use **Tools → Species Photo Editor → Photo settings** to choose display sizes and which life stages, vitality annotations and types of evidence to include. Keep **Unspecified** checked to include observations missing that annotation. The defaults exclude annotated immature stages, dead organisms and indirect evidence such as tracks or fur.

**Both** includes Male, Female and observations with unknown sex. **Male** and **Female** require a corresponding annotation; the animal's sex is often not annotated by iNaturalist users, consequently, the **Male** and **Female** sections often have few entries.

## One-time setup for Ultimate Birds

This addon does not work natively with the [**Ultimate Birds**](https://ankiweb.net/shared/info/331539617) deck as it uses a different image format to the other decks. If you wish to modify the photographs in your bird deck, I have provided a setup script and instructions to convert it into a compatible format.

1. First, export a collection backup with media and scheduling.
2. In Anki Desktop, open **Tools → Manage Note Types → Birds → Fields**. Add a field named exactly `iNaturalist ID`. (Fields can be in any order).
3. Open **Tools → Add-ons**, select **Species Photo Editor**, and click **View Files**. Open the bundled `prepare_birds.py` in a text editor and copy the entire script. Close the dialogs and return to the deck list.
4. Open Anki’s [Debug Console](https://docs.ankiweb.net/misc.html#debug-console) with **Ctrl+Shift+;** or **Cmd+Shift+;** on Mac. Paste into the upper pane and press **Ctrl+Enter** or **Cmd+Return**. This should take around 10 minutes to complete. 

The script converts the original image wrappers to the common gallery format, retaining the existing photographs, captions and credits. It adapts the Birds card templates to render the new format while retaining their existing layout and scripts. It fills blank iNaturalist IDs using unique, active, exact scientific-name matches within birds. Existing IDs, the note type, other fields, tags and scheduling are preserved.

Unsupported galleries are left unchanged and reported. Search for `note:Birds "iNaturalist ID:"` in Browse to find birds with no match. Enter the correct taxon ID manually if the scientific name differs on iNaturalist. If interrupted, run the script again; completed conversions and existing IDs are not overwritten.

Adding a field and changing templates will prompt a [one-way sync](https://docs.ankiweb.net/syncing.html); check that the cards are correct before uploading the updated collection from your computer.

## Requirements and data

The editor runs in Anki Desktop with Qt 6. It requires an internet connection for searches and remote photographs. Searches send taxon IDs and observation filters to iNaturalist. The optional Birds setup script retrieves avian taxonomy information and may search scientific names. Photo previews are requested from the image hosts. The add-on stores remote image links in the note, so photographs may become unavailable if removed at the source.

The blacklist is local to your computer and shared across profiles by taxon ID. Anki Undo restores the note but does not reverse blacklist changes. Clear the current species’ blacklist in Photo settings.

## Acknowledgements

The image-selection workflow follows [anki-animals](https://github.com/Bjoe60/anki-animals). This add-on is independent of the original shared decks.
