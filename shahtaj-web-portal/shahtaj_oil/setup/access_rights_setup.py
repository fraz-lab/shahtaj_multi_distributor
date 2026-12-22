# -*- coding: utf-8 -*-
"""Security & Access Rights Setup Checks.

Handles auto-sync of:
1. Full Accounting Features & Administrator Rights for Admin and Native Distributors
2. Distributor Partner Record Rules
3. Distributor Order Booker Access Rules
4. Order Booker flag recomputations
5. User UI & Financial group synchronization
"""
import logging

_logger = logging.getLogger(__name__)

# Accounting security groups to auto-grant to Admin and Native Distributors
ACCOUNTING_FULL_GROUPS = [
    'account.group_account_manager',   # Accounting: Administrator
    'account.group_account_user',      # Show Full Accounting Features
    'account.group_account_readonly',  # Show Accounting Features - Readonly
]

# Keep in sync with security/shahtaj_partner_access_upgrade.xml + hooks.py
# IMPORTANT: n OR-leaves need (n-1) '|' tokens. Wrong count AND-nests the tail and
# blocks Dist from reading their own partner → Forbidden on res.users (_inherits).
# 11 leaves → 10 '|'.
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

# Same leaves as Dist office read: own Dist shops/staff/walk-ins + shared HQ vendor.
_DESK_PARTNER_DOMAIN = _DISTRIBUTOR_PARTNER_READ_DOMAIN

_BOOKER_SHOP_DOMAIN = """[
    '|', '|',
    ('id', '=', user.partner_id.id),
    '&', ('is_shahtaj_shop', '=', False), ('company_id', 'in', company_ids),
    '&', ('company_id', 'in', company_ids),
    '|', '|',
    ('registered_by_id', '=', user.id),
    ('route_ids.weekly_schedule_ids.order_booker_id', '=', user.id),
    ('shahtaj_visit_task_ids.order_booker_id', '=', user.id),
]"""


def sync_accounting_access_rights(env):
    """Ensure Administrator and Native Distributors have Full Accounting & Readonly features enabled."""
    groups = []
    for xml_id in ACCOUNTING_FULL_GROUPS:
        group = env.ref(xml_id, raise_if_not_found=False)
        if group:
            groups.append(group)

    if not groups:
        _logger.warning("Shahtaj Setup: Accounting groups not found in registry.")
        return

    # Find Administrator (id=1 / admin / root) and native distributor users
    users = env['res.users'].sudo().search([
        '|',
        ('id', '=', 1),
        '|',
        ('login', '=', 'admin'),
        ('shahtaj_is_distributor', '=', True),
    ])

    for user in users:
        user_group_ids = user.group_ids.ids if hasattr(user, 'group_ids') else user.groups_id.ids
        missing_groups = [g for g in groups if g.id not in user_group_ids]
        if missing_groups:
            field_name = 'group_ids' if hasattr(user, 'group_ids') else 'groups_id'
            user.sudo().write({
                field_name: [(4, g.id) for g in missing_groups]
            })
            _logger.info(
                "Shahtaj Setup: Granted accounting rights %s to user %s (%s)",
                [g.name for g in missing_groups], user.name, user.login
            )


def sync_distributor_partner_rules(env):
    """Ensure distributor partner record rules match accounting requirements."""
    shops_rule = env.ref('shahtaj_oil.rule_shahtaj_distributor_shops', raise_if_not_found=False)
    if shops_rule:
        shops_rule.unlink()

    read_rule = env.ref('shahtaj_oil.rule_shahtaj_distributor_partner_read', raise_if_not_found=False)
    office_ops = env.ref('shahtaj_oil.group_shahtaj_office_ops', raise_if_not_found=False)
    if read_rule and office_ops:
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

    # Dist staff contacts should belong to the Dist company (own domain).
    dist_group = env.ref('shahtaj_oil.group_shahtaj_distributor', raise_if_not_found=False)
    if dist_group:
        dists = env['res.users'].sudo().with_context(active_test=False).search([
            ('group_ids', 'in', dist_group.id),
            ('company_id.shahtaj_is_distributor_company', '=', True),
        ])
        for user in dists:
            partner = user.partner_id
            if partner and partner.company_id != user.company_id:
                partner.write({'company_id': user.company_id.id})

    staff = env['res.users'].sudo().with_context(active_test=False).search([
        ('company_id.shahtaj_is_distributor_company', '=', True),
    ])
    for user in staff:
        partner = user.partner_id
        if partner and user.company_id and partner.company_id != user.company_id:
            partner.write({'company_id': user.company_id.id})

    vendor_rule = env.ref('shahtaj_oil.rule_shahtaj_distributor_vendor_read', raise_if_not_found=False)
    if vendor_rule and office_ops:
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

    manager_rule = env.ref('shahtaj_oil.rule_shahtaj_manager_partner_read', raise_if_not_found=False)
    manager_group = env.ref('shahtaj_oil.group_shahtaj_manager', raise_if_not_found=False)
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

    booker_rule = env.ref('shahtaj_oil.rule_shahtaj_shop_booker_own', raise_if_not_found=False)
    if booker_rule:
        booker_rule.write({'domain_force': _BOOKER_SHOP_DOMAIN})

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

    warehouse_rule = env.ref('shahtaj_oil.rule_shahtaj_warehouse_partner', raise_if_not_found=False)
    warehouse_acl = env.ref('shahtaj_oil.group_shahtaj_warehouse_acl', raise_if_not_found=False)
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

    env['res.users'].sudo()._shahtaj_bind_desk_users_to_distributor_company_all()


def sync_distributor_booker_user_rule(env):
    """Keep Dist user rule scoped to own companies (home company in company_ids)."""
    rule = env.ref('shahtaj_oil.rule_shahtaj_distributor_read_staff', raise_if_not_found=False)
    if not rule:
        rule = env.ref('shahtaj_oil.rule_shahtaj_distributor_read_bookers', raise_if_not_found=False)
    office_ops = env.ref('shahtaj_oil.group_shahtaj_office_ops', raise_if_not_found=False)
    if rule and office_ops:
        rule.write({
            'name': 'Distributor: users in own companies',
            'domain_force': """[
                '|',
                ('id', '=', user.id),
                ('company_id', 'in', company_ids),
            ]""",
            'groups': [(6, 0, [office_ops.id])],
            'perm_read': True,
            'perm_write': True,
            'perm_create': False,
            'perm_unlink': False,
            'active': True,
        })


def recompute_shahtaj_order_booker_flags(env):
    """Keep shahtaj_is_order_booker aligned with group membership."""
    Users = env['res.users'].with_context(active_test=False)
    booker_group = env.ref('shahtaj_oil.group_shahtaj_order_booker', raise_if_not_found=False)
    if not booker_group:
        return
    candidates = Users.search([
        '|',
        ('group_ids', 'in', booker_group.ids),
        ('shahtaj_is_order_booker', '=', True),
    ])
    if candidates:
        candidates._recompute_recordset()


def sync_user_ui_and_financial_groups(env):
    """Synchronize distributor UI and financial groups."""
    Users = env['res.users'].sudo()
    if hasattr(Users, '_shahtaj_fix_financial_group_privilege'):
        Users._shahtaj_fix_financial_group_privilege()
    if hasattr(Users, '_sync_all_shahtaj_ui_groups'):
        Users._sync_all_shahtaj_ui_groups()
    if hasattr(Users, '_clear_shahtaj_distributor_flags_on_non_distributors'):
        Users._clear_shahtaj_distributor_flags_on_non_distributors()
    if hasattr(Users, '_sync_all_shahtaj_financial_groups'):
        Users._sync_all_shahtaj_financial_groups()
