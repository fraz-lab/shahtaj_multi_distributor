# -*- coding: utf-8 -*-
"""Fix Dist partner rule OR-count so Dist can read own contact / user."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    from odoo.addons.shahtaj_oil.setup import run_all_setup_checks
    run_all_setup_checks(env)
