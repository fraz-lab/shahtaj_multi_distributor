# -*- coding: utf-8 -*-
"""HQ UI: keep Products; strip Dist catalog pack so Inventory / Add Stock are hidden."""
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
    if not catalog or not users:
        return
    dist = env.ref('shahtaj_oil.group_shahtaj_distributor', raise_if_not_found=False)
    manager = env.ref('shahtaj_oil.group_shahtaj_manager', raise_if_not_found=False)
    office_ids = set()
    if dist:
        office_ids.add(dist.id)
    if manager:
        office_ids.add(manager.id)
    for user in users:
        if office_ids & set(user.group_ids.ids):
            continue
        if catalog in user.group_ids:
            user.write({'group_ids': [(3, catalog.id)]})
