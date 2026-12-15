# -*- coding: utf-8 -*-
"""HQ: keep Products menus; strip Dist catalog pack (Inventory) from Manufacturer."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    mfg = env.ref('shahtaj_oil.group_shahtaj_manufacturer', raise_if_not_found=False)
    catalog = env.ref(
        'shahtaj_oil.group_shahtaj_ui_pack_catalog', raise_if_not_found=False,
    )
    if not mfg:
        return
    users = env['res.users'].with_context(active_test=False).search([
        ('group_ids', 'in', mfg.ids),
    ])
    if users:
        users._sync_shahtaj_ui_groups()
    # Extra safety: pure HQ users must not retain Dist Inventory pack.
    if catalog and users:
        dist = env.ref('shahtaj_oil.group_shahtaj_distributor', raise_if_not_found=False)
        manager = env.ref('shahtaj_oil.group_shahtaj_manager', raise_if_not_found=False)
        office = []
        if dist:
            office.append(dist.id)
        if manager:
            office.append(manager.id)
        for user in users:
            if office and set(office) & set(user.group_ids.ids):
                continue
            if catalog in user.group_ids:
                user.write({'group_ids': [(3, catalog.id)]})
