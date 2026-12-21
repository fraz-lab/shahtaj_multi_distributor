# -*- coding: utf-8 -*-
"""Force Dist isolation rules that stayed frozen, and stamp Dist staff partners."""

PARTNER_READ_DOMAIN = """[
    '|', '|', '|', '|', '|', '|', '|', '|', '|', '|',
    ('id', '=', user.partner_id.id),
    ('id', '=', user.company_id.partner_id.id),
    '&', ('is_shahtaj_shop', '=', True), ('company_id', 'in', company_ids),
    '&', ('parent_id.is_shahtaj_shop', '=', True), ('company_id', 'in', company_ids),
    '&', ('commercial_partner_id.is_shahtaj_shop', '=', True), ('company_id', 'in', company_ids),
    '&', ('partner_share', '=', False), ('company_id', 'in', company_ids),
    '&', ('customer_rank', '>', 0), ('company_id', 'in', company_ids),
    '&', ('user_ids.shahtaj_is_order_booker', '=', True), ('company_id', 'in', company_ids),
    '&', ('user_ids.shahtaj_is_delivery_man', '=', True), ('company_id', 'in', company_ids),
    '&', ('supplier_rank', '>', 0), '|', ('company_id', '=', False), ('company_id', 'in', company_ids),
    '&', ('shahtaj_is_walk_in', '=', True), ('company_id', 'in', company_ids),
]"""

MANAGER_READ_DOMAIN = """[
    '|', '|', '|', '|', '|', '|',
    ('id', '=', user.partner_id.id),
    ('id', '=', user.company_id.partner_id.id),
    '&', ('is_shahtaj_shop', '=', True), ('company_id', 'in', company_ids),
    '&', ('parent_id.is_shahtaj_shop', '=', True), ('company_id', 'in', company_ids),
    '&', ('commercial_partner_id.is_shahtaj_shop', '=', True), ('company_id', 'in', company_ids),
    '&', ('partner_share', '=', False), ('company_id', 'in', company_ids),
    '&', ('customer_rank', '>', 0), ('company_id', 'in', company_ids),
]"""

VENDOR_READ_DOMAIN = """[
    '&', ('supplier_rank', '>', 0),
    '|', ('company_id', '=', False), ('company_id', 'in', company_ids),
]"""

BOOKER_SHOP_DOMAIN = """[
    '|', '|',
    ('id', '=', user.partner_id.id),
    '&', ('is_shahtaj_shop', '=', False), ('company_id', 'in', company_ids),
    '&', ('company_id', 'in', company_ids),
    '|', '|',
    ('registered_by_id', '=', user.id),
    ('route_ids.weekly_schedule_ids.order_booker_id', '=', user.id),
    ('shahtaj_visit_task_ids.order_booker_id', '=', user.id),
]"""

DM_PARTNER_DOMAIN = """[
    '|', '|', '|', '|',
    '&', ('is_shahtaj_shop', '=', True), ('company_id', 'in', company_ids),
    '&', ('shahtaj_is_walk_in', '=', True), ('company_id', 'in', company_ids),
    '&', ('partner_share', '=', False), ('company_id', 'in', company_ids),
    ('id', '=', user.partner_id.id),
    ('id', '=', user.company_id.partner_id.id),
]"""


def migrate(cr, version):
    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})
    updates = {
        'shahtaj_oil.rule_shahtaj_distributor_partner_read': PARTNER_READ_DOMAIN,
        'shahtaj_oil.rule_shahtaj_manager_partner_read': MANAGER_READ_DOMAIN,
        'shahtaj_oil.rule_shahtaj_distributor_vendor_read': VENDOR_READ_DOMAIN,
        'shahtaj_oil.rule_shahtaj_shop_booker_own': BOOKER_SHOP_DOMAIN,
        'shahtaj_oil.rule_shahtaj_delivery_man_partner': DM_PARTNER_DOMAIN,
    }
    for xmlid, domain in updates.items():
        rule = env.ref(xmlid, raise_if_not_found=False)
        if not rule:
            continue
        rule.write({'domain_force': domain})
        env['ir.model.data'].search([
            ('module', '=', 'shahtaj_oil'),
            ('name', '=', xmlid.split('.', 1)[1]),
        ]).write({'noupdate': False})

    env['res.company']._shahtaj_backfill_company_ids()
