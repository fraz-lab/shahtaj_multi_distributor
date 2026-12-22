# -*- coding: utf-8 -*-
"""Ensure HQ and Dist tax groups exist so new taxes can be saved."""


def migrate(cr, version):
    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})
    env['res.company']._shahtaj_sync_all_distributor_taxes()
