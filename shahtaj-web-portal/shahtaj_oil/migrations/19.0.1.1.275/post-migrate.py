# -*- coding: utf-8 -*-
"""Isolate desk contacts, bind KPO/Warehouse to Dist, and scope catalog uniqueness."""


def migrate(cr, version):
    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})
    env['res.users']._shahtaj_bind_desk_users_to_distributor_company_all()
    env['res.users'].sudo().with_context(active_test=False).search([
        ('company_id.shahtaj_is_distributor_company', '=', True),
    ])._shahtaj_stamp_distributor_partner_company()
    env['res.company']._shahtaj_backfill_company_ids()

    cr.execute("ALTER TABLE shahtaj_expense_category DROP CONSTRAINT IF EXISTS shahtaj_expense_category_name_uniq")
    cr.execute("ALTER TABLE shahtaj_field_report_tag DROP CONSTRAINT IF EXISTS shahtaj_field_report_tag_code_uniq")
    cr.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS shahtaj_expense_category_name_company_uidx
        ON shahtaj_expense_category (name, COALESCE(company_id, 0))
        """
    )
    cr.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS shahtaj_field_report_tag_code_company_uidx
        ON shahtaj_field_report_tag (code, COALESCE(company_id, 0))
        """
    )
