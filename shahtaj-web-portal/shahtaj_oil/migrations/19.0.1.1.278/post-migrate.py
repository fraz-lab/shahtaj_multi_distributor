# -*- coding: utf-8 -*-
"""Keep HQ and Dist tax groups aligned with each company country."""


def migrate(cr, version):
    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})
    env['res.company']._shahtaj_sync_all_distributor_taxes()
