# -*- coding: utf-8 -*-
"""Copy HQ taxes onto each Dist so orders and invoices can use them."""


def migrate(cr, version):
    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})
    env['res.company']._shahtaj_sync_all_distributor_taxes()
