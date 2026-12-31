`batch_cache_path`: optional absolute path to the existing `species_image_cache.sqlite3` used by the batch updater. Set this to share the API request ledger. Use forward slashes in Windows paths, e.g. `C:/Users/yourname/Downloads/species_image_cache.sqlite3`.

The rejection database is always shared at `~/.anki-species-photos/state.sqlite3` (including the companion v9 updater). It is local to the computer and is not synced by AnkiWeb.

**replacement_sizes**: List of allowed replacement image resolutions. Edit in Tools > Species Photo Editor > Photo settings. Defaults to large, medium, and small.

Use the settings window to select included values. Unspecified is independent for each group. A null included_values setting retains previous filter choices or uses the defaults on a new installation.
