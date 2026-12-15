# -*- coding: utf-8 -*-
"""Ensure Manufacturer users get catalog native UI (Products menus)."""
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
        users._sync_shahtaj_ui_groups()
