# -*- coding: utf-8 -*-
"""Module install hooks."""

from odoo import SUPERUSER_ID, api

# Keep in sync with security/shahtaj_partner_access_upgrade.xml
_DISTRIBUTOR_PARTNER_READ_DOMAIN = """[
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

_MANAGER_PARTNER_READ_DOMAIN = """[
    '|', '|', '|', '|', '|', '|',
    ('id', '=', user.partner_id.id),
    ('id', '=', user.company_id.partner_id.id),
    '&', ('is_shahtaj_shop', '=', True), ('company_id', 'in', company_ids),
    '&', ('parent_id.is_shahtaj_shop', '=', True), ('company_id', 'in', company_ids),
    '&', ('commercial_partner_id.is_shahtaj_shop', '=', True), ('company_id', 'in', company_ids),
    '&', ('partner_share', '=', False), ('company_id', 'in', company_ids),
    '&', ('customer_rank', '>', 0), ('company_id', 'in', company_ids),
]"""

_VENDOR_READ_DOMAIN = "['&', ('supplier_rank', '>', 0), '|', ('company_id', '=', False), ('company_id', 'in', company_ids)]"

_DESK_PARTNER_DOMAIN = _DISTRIBUTOR_PARTNER_READ_DOMAIN


def _distributor_booker_user_domain(booker_group_id):
    """Domain text: distributors may read/write their own user and order bookers."""
    return f"""[
    '|', '|',
    ('group_ids', 'in', [{booker_group_id}]),
    ('shahtaj_is_order_booker', '=', True),
    ('id', '=', user.id),
]"""


def _sync_distributor_booker_user_rule(env):
    """Keep Dist staff user rule company-scoped."""
    from .setup.access_rights_setup import sync_distributor_booker_user_rule
    sync_distributor_booker_user_rule(env)


def ensure_res_users_delivery_man_column(cr):
    """Create res_users.shahtaj_is_delivery_man before ORM SELECTs it.

    Stored fields on res.users are loaded on every cron/HTTP user fetch. If
    Python defines the field before the module is upgraded, PostgreSQL raises
    UndefinedColumn and every cron dies.
    """
    from odoo.tools.sql import (
        column_exists,
        create_column,
        create_index,
        index_exists,
        make_index_name,
    )
    if not column_exists(cr, 'res_users', 'shahtaj_is_delivery_man'):
        create_column(
            cr, 'res_users', 'shahtaj_is_delivery_man', 'boolean',
            comment='Is Delivery Man',
        )
    index_name = make_index_name('res_users', 'shahtaj_is_delivery_man')
    if not index_exists(cr, index_name):
        create_index(cr, index_name, 'res_users', ['shahtaj_is_delivery_man'])


def _recompute_shahtaj_order_booker_flags(env):
    """Keep shahtaj_is_order_booker aligned with group membership."""
    Users = env['res.users'].with_context(active_test=False)
    booker_group = env.ref('shahtaj_oil.group_shahtaj_order_booker')
    candidates = Users.search([
        '|',
        ('group_ids', 'in', booker_group.ids),
        ('shahtaj_is_order_booker', '=', True),
    ])
    if candidates:
        candidates._recompute_recordset()


def _recompute_shahtaj_delivery_man_flags(env):
    """Keep shahtaj_is_delivery_man aligned with group membership."""
    Users = env['res.users'].with_context(active_test=False)
    dm_group = env.ref(
        'shahtaj_oil.group_shahtaj_delivery_man',
        raise_if_not_found=False,
    )
    if not dm_group:
        return
    candidates = Users.search([
        '|',
        ('group_ids', 'in', dm_group.ids),
        ('shahtaj_is_delivery_man', '=', True),
    ])
    if candidates:
        candidates._recompute_recordset(['shahtaj_is_delivery_man'])


def _sync_distributor_partner_rules(env):
    """Ensure distributor partner record rules match accounting requirements."""
    shops_rule = env.ref(
        'shahtaj_oil.rule_shahtaj_distributor_shops',
        raise_if_not_found=False,
    )
    if shops_rule:
        shops_rule.unlink()

    read_rule = env.ref(
        'shahtaj_oil.rule_shahtaj_distributor_partner_read',
        raise_if_not_found=False,
    )
    office_ops = env.ref('shahtaj_oil.group_shahtaj_office_ops')
    if read_rule:
        read_rule.write({
            'name': 'Distributor: read shops and staff contacts',
            'domain_force': _DISTRIBUTOR_PARTNER_READ_DOMAIN,
            'groups': [(6, 0, [office_ops.id])],
            'perm_read': True,
            'perm_write': False,
            'perm_create': False,
            'perm_unlink': False,
            'active': True,
        })

    # Never attach this to purchase.group_purchase_user: Odoo puts Administrator
    # (uid=2) in Purchase Manager, and a vendor-only partner rule then blocks
    # reading their own user (res.users inherits res.partner).
    vendor_rule = env.ref(
        'shahtaj_oil.rule_shahtaj_distributor_vendor_read',
        raise_if_not_found=False,
    )
    if vendor_rule:
        vendor_rule.write({
            'name': 'Distributor: read vendor contacts',
            'domain_force': _VENDOR_READ_DOMAIN,
            'groups': [(6, 0, [office_ops.id])],
            'perm_read': True,
            'perm_write': False,
            'perm_create': False,
            'perm_unlink': False,
            'active': True,
        })

    manager_rule = env.ref(
        'shahtaj_oil.rule_shahtaj_manager_partner_read',
        raise_if_not_found=False,
    )
    manager_group = env.ref(
        'shahtaj_oil.group_shahtaj_manager',
        raise_if_not_found=False,
    )
    if manager_rule and manager_group:
        manager_rule.write({
            'name': 'Manager: read shops and customers',
            'domain_force': _MANAGER_PARTNER_READ_DOMAIN,
            'groups': [(6, 0, [manager_group.id])],
            'perm_read': True,
            'perm_write': False,
            'perm_create': False,
            'perm_unlink': False,
            'active': True,
        })

    kpo_rule = env.ref('shahtaj_oil.rule_shahtaj_kpo_partner', raise_if_not_found=False)
    kpo_acl = env.ref('shahtaj_oil.group_shahtaj_kpo_acl', raise_if_not_found=False)
    if kpo_rule and kpo_acl:
        kpo_rule.write({
            'name': 'KPO: shops, staff, and vendors in own companies',
            'domain_force': _DESK_PARTNER_DOMAIN,
            'groups': [(6, 0, [kpo_acl.id])],
            'perm_read': True,
            'perm_write': True,
            'perm_create': True,
            'perm_unlink': False,
            'active': True,
        })

    warehouse_rule = env.ref(
        'shahtaj_oil.rule_shahtaj_warehouse_partner',
        raise_if_not_found=False,
    )
    warehouse_acl = env.ref(
        'shahtaj_oil.group_shahtaj_warehouse_acl',
        raise_if_not_found=False,
    )
    if warehouse_rule and warehouse_acl:
        warehouse_rule.write({
            'name': 'Warehouse: shops and staff contacts in own companies',
            'domain_force': _DESK_PARTNER_DOMAIN,
            'groups': [(6, 0, [warehouse_acl.id])],
            'perm_read': True,
            'perm_write': False,
            'perm_create': False,
            'perm_unlink': False,
            'active': True,
        })


def _enable_purchase_ok_on_storable_products(env):
    """Allow existing warehouse products on native purchase orders.

    SHAHTAJ-LEGACY stays non-purchasable (service / opening-balance product).
    """
    templates = env['product.template'].with_context(active_test=False).search([
        ('purchase_ok', '=', False),
        ('is_storable', '=', True),
        '|',
        ('default_code', '=', False),
        ('default_code', '!=', 'SHAHTAJ-LEGACY'),
    ])
    if templates:
        templates.write({'purchase_ok': True})


def _sync_dm_accounting(env):
    for company in env['res.company'].sudo().search([]):
        company._shahtaj_ensure_dm_accounting()


def post_init_hook(env):
    """Unified module installation/upgrade entry point."""
    from .setup import run_all_setup_checks
    run_all_setup_checks(env)


def migrate_distributor_partner_rules(cr):
    env = api.Environment(cr, SUPERUSER_ID, {})
    _sync_distributor_partner_rules(env)
