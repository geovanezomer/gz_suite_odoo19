# Website Export/Import - Odoo 19

Clone an Odoo website from one instance to another using a ZIP file.
Only exports **user-created content** — pages you built, images you uploaded,
CSS/JS you customized. Odoo's internal framework (layout, header templates,
core assets) is skipped because it already exists on the target instance.

---

## What Gets Exported

| Data                  | Description                                                      |
|-----------------------|------------------------------------------------------------------|
| **Pages**             | All pages you created via the website builder (URL, content, SEO)|
| **Views**             | Page templates + views you manually edited (header/footer tweaks)|
| **Menus**             | Full menu hierarchy including mega menus                         |
| **Images/Media**      | User-uploaded images and files used in your pages                |
| **CSS/JS Assets**     | Custom color palettes, fonts, SCSS overrides (`/_custom/` only)  |
| **Snippet Filters**   | Dynamic snippet data sources                                     |
| **URL Redirects**     | 301/302 redirect rules                                          |
| **Website Settings**  | Logo, favicon, social links, analytics keys, custom head/footer code, CDN config |

## What Is NOT Exported

- Odoo framework views (`website.layout`, `website.header_default`, etc.)
- Unmodified Copy-on-Write (COW) copies of built-in templates
- Core module assets (Odoo's own CSS/JS)
- Module-installed images (default snippet images, theme stock photos)
- Database records from other apps (products, blog posts, etc.)

---

## Requirements

- Odoo 19 (Community or Enterprise)
- `website` module installed
- User must have the **Website Designer** group (`website.group_website_designer`)
- Source and target instances should be the **same Odoo version** (19.0)

---

## Installation

1. Place the `website_export_import` folder in your addons path.
2. Update the apps list: **Settings > General Settings > Update Apps List**
3. Search for **"Website Export/Import"** and click **Install**.

Or from the command line:

```bash
./odoo-bin -u website_export_import -d <your_database>
```

---

## How to Export a Website

1. Go to **Website > Configuration > Export Website**
2. Select the website you want to export from the dropdown
3. Check/uncheck the data types you want to include:
   - Export Views
   - Export Pages
   - Export Menus
   - Export Images/Media
   - Export CSS/JS Assets
   - Export Snippet Filters
   - Export URL Redirects
   - Export Website Settings
4. Click **Export**
5. A ZIP file is generated — click the download link to save it

The ZIP file is named `website_export_<website_name>_<date>.zip`.

### ZIP File Structure

```
website_export_My_Website_20260302.zip
├── manifest.json                          # Export metadata
├── views/views.json                       # Page views + customized views
├── pages/pages.json                       # Page records (URLs, SEO, options)
├── menus/menus.json                       # Menu hierarchy
├── assets/assets.json                     # Custom CSS/JS asset records
├── attachments/
│   ├── attachments.json                   # Attachment metadata
│   └── files/                             # Binary files (images, fonts, etc.)
│       ├── 123.png
│       ├── 456.jpg
│       └── ...
├── snippet_filters/snippet_filters.json   # Snippet filter definitions
├── redirects/redirects.json               # URL redirect rules
└── website_settings.json                  # Website configuration
```

---

## How to Import a Website

1. Go to **Website > Configuration > Import Website**
2. Upload the ZIP file exported from the source instance
3. Click **Preview** — you will see:
   - Source database, website name, export date, Odoo version
   - Count of views, pages, menus, attachments, assets, filters, redirects
4. Enter a **name** for the new website (auto-filled from the export)
5. Select the **company** for the new website
6. Click **Import**
7. A **new website** is created with all the imported data
8. Review the import log for any warnings or errors

### Important Notes

- Import **always creates a new website** — it never modifies existing websites
- The new website gets its own separate pages, menus, and assets
- Image IDs are remapped automatically (old IDs from source -> new IDs on target)
- Asset bundle caches are cleared after import so CSS/JS compiles fresh
- After import, visit the new website and click **Edit** to verify everything works

---

## Switching to the Imported Website

After import, to view and use the new website:

1. Go to **Website > Configuration > Settings**
2. At the top, use the website switcher to select the newly imported website
3. Or access it directly if you set a domain for it

---

## Troubleshooting

### "Required field is missing" when clicking Preview
- Make sure you uploaded a valid ZIP file
- Restart the Odoo server and upgrade the module:
  ```bash
  ./odoo-bin -u website_export_import -d <your_database> --stop-after-init
  ```

### Website editor (Edit button) not working after import
- The module clears asset caches automatically after import
- If you still see errors, manually clear the cache:
  **Settings > Technical > Clear Assets Bundles** (in debug mode)
- Or append `?debug=assets` to the URL and hard-refresh the browser

### Images not showing on imported website
- Make sure you checked **Export Images/Media** during export
- Check the import log for attachment errors
- Images referenced in page content are automatically detected and exported

### Custom CSS/JS not applied
- Only `/_custom/` assets are exported (user customizations made via the website editor)
- The target instance must have the same Odoo modules installed
- Check the import log — assets without a backing attachment are skipped

### Pages not found (404)
- Verify the pages were imported by checking the import log
- Make sure you are browsing the correct website (use the website switcher)
- Check that pages are published: **Website > Pages** and toggle the "Published" switch

---

## Technical Details

### Export Filters

**Views** are filtered to only include:
- Views linked to a `website.page` record (user-created pages)
- Views with `arch_updated = True` (manually edited via the website builder)

**Assets** are filtered to only include:
- `ir.asset` records where `path` contains `/_custom/`

**Attachments** are filtered to only include:
- Attachments referenced in exported HTML content (`/web/image/<id>`, `/web/content/<id>`)
- User-uploaded images (no `ir.model.data` XML ID = not from a module)
- Custom asset files with `/_custom/` URLs

### Import Process Order

The import follows a strict order to resolve dependencies:

1. **Attachments** (needed first for image ID remapping)
2. **Views** (base views first, then inherited — image refs remapped)
3. **Pages** (linked to imported views)
4. **Menus** (multi-pass for parent-child hierarchy)
5. **Assets** (validates backing attachments exist)
6. **Snippet Filters**
7. **URL Redirects**
8. **Website Settings**
9. **Clear asset bundle cache** (forces fresh CSS/JS compilation)

### Key Mechanisms

- **Image remapping**: `/web/image/<old_id>` and `/web/content/<old_id>` in HTML content are replaced with new attachment IDs
- **View inheritance**: Parent views are resolved by `key` field — first from imported views, then from existing base module views
- **Menu hierarchy**: Multi-pass algorithm (up to 10 levels deep) resolves parent-child relationships using old-to-new ID mapping
- **COW bypass**: Views and assets are created with `no_cow=True` context to prevent Odoo's Copy-on-Write from interfering
- **Group preservation**: Security groups on views/pages/menus are preserved via XML ID resolution

---

## License

LGPL-3
