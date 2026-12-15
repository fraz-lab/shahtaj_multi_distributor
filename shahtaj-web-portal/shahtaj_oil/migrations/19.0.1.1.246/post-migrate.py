# -*- coding: utf-8 -*-
"""Ensure Dist res.users rule is own-company domain after 1.1.246."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    from odoo.addons.shahtaj_oil.setup import run_all_setup_checks
    run_all_setup_checks(env)
