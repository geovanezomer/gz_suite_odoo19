{
    'name': 'Website Export/Import',
    'version': '19.0.1.1.0',
    'category': 'Website',
    'summary': 'Export and import website data between Odoo instances',
    'description': """
Website Export/Import
=====================
Clone a website from one Odoo 19 instance to another.
Exports pages, views, menus, images, CSS/JS customizations,
snippet filters, URL redirects, and website settings as a ZIP file.
    """,
    'author': 'HSxTech',
    'website': 'https://hsxtech.net',
    'depends': ['website'],
    'data': [
        'security/ir.model.access.csv',
        'views/website_export_wizard_views.xml',
        'views/website_import_wizard_views.xml',
        'views/menu_views.xml',
    ],
    'images': [
        'static/description/banner.gif',
        'static/description/icon.png',
    ],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
    'price': 9.99,
    'currency': 'USD',
}
