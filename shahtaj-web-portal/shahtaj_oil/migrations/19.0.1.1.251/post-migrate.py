# -*- coding: utf-8 -*-
"""HQ: catalog pack + stock.user so Product List / Inventory work without stock.move ACL errors."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    mfg = env.ref('shahtaj_oil.group_shahtaj_manufacturer', raise_if_not_found=False)
    if not mfg:
        return
    users = env['res.users'].with_context(active_test=False).search([
        ('group_ids', 'in', mfg.ids),
    ])
    if users:
        # Re-apply implied groups (catalog pack, stock.user) then UI sync.
        users.write({'group_ids': [(4, mfg.id)]})
        users._sync_shahtaj_ui_groups()
