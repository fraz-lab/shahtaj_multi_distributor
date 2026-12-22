# -*- coding: utf-8 -*-
"""Stamp Dist staff contacts so new bookers, DMs, and office users stay visible."""


def migrate(cr, version):
    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})
    env['res.users'].sudo().with_context(active_test=False).search([
        ('company_id.shahtaj_is_distributor_company', '=', True),
    ])._shahtaj_stamp_distributor_partner_company()
