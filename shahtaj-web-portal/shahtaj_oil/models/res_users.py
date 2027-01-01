# -*- coding: utf-8 -*-
"""Extend users with booker profile, online status, and dashboard stats.

Distributor hubs read these computed fields for tasks, schedules, and targets.
"""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied, AccessError, UserError, ValidationError
from odoo.osv import expression

from .shahtaj_visit_task import shahtaj_week_bounds

# Treat booker as online if seen within this many minutes (Flutter heartbeat).
ONLINE_THRESHOLD_MINUTES = 5
# Soft "away" window after online expires (still recent, not fully offline).
AWAY_THRESHOLD_MINUTES = 15


class ResUsers(models.Model):
    _inherit = 'res.users'

    def _shahtaj_hq_user_admin_access(self):
        """Settings admins manage Dist field staff even when HQ is the current company."""
        return (
            not self.env.su
            and self.env.user.has_group('base.group_system')
        )

    def _shahtaj_hq_manufacturer_access(self):
        """Manufacturer HQ manages Dist field staff across companies."""
        return (
            not self.env.su
            and not self.env.user.has_group('base.group_system')
            and self.env.user.has_group('shahtaj_oil.group_shahtaj_manufacturer')
        )

    def _shahtaj_hq_field_staff_ui(self):
        """Native HQ Field Staff screens pass this context so admin stays scoped."""
        return bool(self.env.context.get('shahtaj_hq_field_staff'))

    def _shahtaj_hq_restricted_field_staff_access(self):
        """HQ sees Dist order bookers and delivery men only.

        Manufacturer is always limited to field staff. Settings admins keep
        normal Users access, and use the same field-staff scope on HQ screens.
        """
        if self._shahtaj_hq_manufacturer_access():
            return True
        return (
            self._shahtaj_hq_user_admin_access()
            and self._shahtaj_hq_field_staff_ui()
        )

    def _shahtaj_hq_visible_user_domain(self):
        return [
            '|',
            ('id', '=', self.env.uid),
            '&',
            '|',
            ('shahtaj_is_order_booker', '=', True),
            ('shahtaj_is_delivery_man', '=', True),
            ('company_id.shahtaj_is_distributor_company', '=', True),
        ]

    def _shahtaj_hq_user_is_visible(self, user):
        if user.id == self.env.uid:
            return True
        return bool(
            (user.shahtaj_is_order_booker or user.shahtaj_is_delivery_man)
            and user.company_id.shahtaj_is_distributor_company
        )

    @api.model
    def _search(
        self,
        domain,
        offset=0,
        limit=None,
        order=None,
        *,
        active_test=True,
        bypass_access=False,
    ):
        """Keep HQ field staff lists visible when the current company is HQ.

        Archived Dist order bookers and delivery men stay hidden from a HQ-only
        company switcher unless the search runs with HQ field-staff access.
        """
        if not bypass_access and not self.env.su and self._shahtaj_hq_restricted_field_staff_access():
            self.browse().check_access('read')
            domain = expression.AND([domain or [], self._shahtaj_hq_visible_user_domain()])
            return super(ResUsers, self.sudo())._search(
                domain,
                offset=offset,
                limit=limit,
                order=order,
                active_test=active_test,
                bypass_access=True,
            )
        return super()._search(
            domain,
            offset=offset,
            limit=limit,
            order=order,
            active_test=active_test,
            bypass_access=bypass_access,
        )

    def _check_access(self, operation):
        """Allow HQ to open and restore archived Dist field staff records."""
        if self._shahtaj_hq_restricted_field_staff_access():
            Access = self.env['ir.model.access']
            if Access.check(self._name, operation, raise_exception=False):
                visible = self.sudo().with_context(active_test=False).filtered(
                    self._shahtaj_hq_user_is_visible
                )
                forbidden = self - self.browse(visible.ids)
                if not forbidden:
                    return None
        return super()._check_access(operation)

    shahtaj_employee_code = fields.Char(string='Booker Code')
    shahtaj_last_seen_at = fields.Datetime(
        string='Last Seen Online',
        readonly=True,
        help='Last time this order booker was seen online via the mobile app or Odoo web.',
    )
    shahtaj_is_order_booker = fields.Boolean(
        string='Is Order Booker',
        compute='_compute_shahtaj_is_order_booker',
        store=True,
        index=True,
    )
    shahtaj_is_delivery_man = fields.Boolean(
        string='Is Delivery Man',
        compute='_compute_shahtaj_is_delivery_man',
        store=True,
        index=True,
    )
    shahtaj_assigned_booker_ids = fields.Many2many(
        'res.users',
        'shahtaj_delivery_man_booker_rel',
        'delivery_man_id',
        'booker_id',
        string='Assigned Order Bookers',
        domain="[('shahtaj_is_order_booker', '=', True), ('company_id', '=', company_id)]",
        help='Order bookers whose orders this delivery man will deliver.',
    )
    shahtaj_assigned_booker_count = fields.Integer(
        string='Bookers',
        compute='_compute_shahtaj_dm_stats',
    )
    shahtaj_pending_delivery_count = fields.Integer(
        string='Pending Deliveries',
        compute='_compute_shahtaj_dm_stats',
    )
    shahtaj_dm_job_ids = fields.One2many(
        'shahtaj.dm.delivery',
        'delivery_man_id',
        string='Assigned Delivery Jobs',
    )
    shahtaj_dm_job_count = fields.Integer(
        string='Delivery Jobs',
        compute='_compute_shahtaj_dm_stats',
    )
    shahtaj_dm_jobs_today_count = fields.Integer(
        string='Jobs Today',
        compute='_compute_shahtaj_dm_stats',
    )
    shahtaj_van_location_id = fields.Many2one(
        'stock.location',
        string='Van Location',
        compute='_compute_shahtaj_dm_van_snapshot',
    )
    shahtaj_van_qty_on_hand = fields.Float(
        string='Qty on Van',
        compute='_compute_shahtaj_dm_van_snapshot',
        digits='Product Unit of Measure',
    )
    shahtaj_van_sku_count = fields.Integer(
        string='Products on Van',
        compute='_compute_shahtaj_dm_van_snapshot',
    )
    shahtaj_dm_on_van_for_shops = fields.Float(
        string='Loaded for Shops',
        compute='_compute_shahtaj_dm_van_snapshot',
        digits='Product Unit of Measure',
        help='Picked to van but not yet delivered to shops (all open jobs).',
    )
    shahtaj_dm_picked_today = fields.Float(
        string='Picked Today',
        compute='_compute_shahtaj_dm_van_snapshot',
        digits='Product Unit of Measure',
    )
    shahtaj_dm_delivered_today = fields.Float(
        string='Delivered Today',
        compute='_compute_shahtaj_dm_van_snapshot',
        digits='Product Unit of Measure',
    )
    shahtaj_van_stock_html = fields.Html(
        string='Van Stock',
        compute='_compute_shahtaj_dm_van_snapshot',
        sanitize=False,
    )
    shahtaj_dm_recent_activity_html = fields.Html(
        string='Recent Pick & Deliver',
        compute='_compute_shahtaj_dm_van_snapshot',
        sanitize=False,
    )
    shahtaj_dm_dispatchable_order_ids = fields.Many2many(
        'sale.order',
        string='Orders to Dispatch',
        compute='_compute_shahtaj_dm_dispatchable_orders',
        help='Confirmed orders still to deliver that this delivery man can be assigned to.',
    )
    shahtaj_dm_dispatchable_order_count = fields.Integer(
        string='Orders to Dispatch',
        compute='_compute_shahtaj_dm_dispatchable_orders',
    )
    shahtaj_dm_walk_in_order_ids = fields.Many2many(
        'sale.order',
        string='Walk-in Orders',
        compute='_compute_shahtaj_dm_walk_in_orders',
    )
    shahtaj_dm_walk_in_order_count = fields.Integer(
        string='Walk-in Orders',
        compute='_compute_shahtaj_dm_walk_in_orders',
    )
    shahtaj_dm_wallet_balance = fields.Monetary(
        string='DM Wallet Balance',
        compute='_compute_shahtaj_dm_wallet_balance',
        currency_field='company_currency_id',
        help='Cash collected into DMCASH not yet settled to bank.',
    )
    company_currency_id = fields.Many2one(
        related='company_id.currency_id',
        string='Company Currency',
        readonly=True,
    )
    shahtaj_online_status = fields.Selection(
        [
            ('online', 'Online'),
            ('away', 'Away'),
            ('offline', 'Offline'),
        ],
        string='Online Status',
        compute='_compute_shahtaj_online_status',
        store=True,
        index=True,
        help='Based on mobile heartbeat last-seen. Refreshed by a light cron.',
    )
    shahtaj_im_status = fields.Char(
        related='partner_id.im_status',
        string='Odoo Presence',
        readonly=True,
    )
    shahtaj_schedule_ids = fields.One2many(
        'shahtaj.weekly.schedule',
        'order_booker_id',
        string='Weekly Schedules',
    )
    shahtaj_visit_task_ids = fields.One2many(
        'shahtaj.visit.task',
        'order_booker_id',
        string='Visit Tasks',
    )
    shahtaj_task_today_ids = fields.One2many(
        'shahtaj.visit.task',
        compute='_compute_task_subsets',
        string='Tasks Today',
    )
    shahtaj_task_week_ids = fields.One2many(
        'shahtaj.visit.task',
        compute='_compute_task_subsets',
        string='Tasks This Week',
    )
    shahtaj_task_history_ids = fields.One2many(
        'shahtaj.visit.task',
        compute='_compute_task_subsets',
        string='Task History',
    )
    shahtaj_schedule_count = fields.Integer(compute='_compute_shahtaj_stats')
    shahtaj_target_ids = fields.One2many(
        'shahtaj.visit.target',
        'order_booker_id',
        string='Targets',
    )
    shahtaj_target_count = fields.Integer(compute='_compute_shahtaj_stats')
    shahtaj_task_today_total = fields.Integer(compute='_compute_shahtaj_stats')
    shahtaj_task_today_pending = fields.Integer(compute='_compute_shahtaj_stats')
    shahtaj_task_today_done = fields.Integer(compute='_compute_shahtaj_stats')
    shahtaj_task_today_progress = fields.Float(
        string='Today Progress %',
        compute='_compute_shahtaj_stats',
    )
    shahtaj_week_task_total = fields.Integer(compute='_compute_shahtaj_stats')
    shahtaj_week_task_done = fields.Integer(compute='_compute_shahtaj_stats')
    shahtaj_week_task_progress = fields.Float(
        string='Week Progress %',
        compute='_compute_shahtaj_stats',
    )
    shahtaj_dm_delivery_today_ids = fields.One2many(
        'shahtaj.dm.delivery',
        compute='_compute_shahtaj_dm_delivery_today',
        string='Deliveries Today',
    )
    shahtaj_active_target_progress = fields.Float(
        string='Target Progress %',
        compute='_compute_shahtaj_stats',
    )
    shahtaj_active_target_summary = fields.Char(
        string='Active Target',
        compute='_compute_shahtaj_stats',
    )
    shahtaj_custom_frontend = fields.Boolean(
        string='Use Custom Frontend',
        default=False,
        help=(
            'Web portal roles (Manufacturer, Distributor, Manager, KPO, Warehouse). '
            'When enabled, login uses the Shahtaj custom portal for that role. '
            'When disabled, login uses the native Odoo / Shahtaj backend. '
            'Hidden and forced off for Order Booker and Delivery Man.'
        ),
    )
    shahtaj_distributor_financial_access = fields.Boolean(
        string='Financial & Pricing Access',
        default=False,
        help=(
            'Distributor only — always ON. Distributors always have invoices, '
            'payments, bank/cash, P&L, shop balances, and product pricing. '
            'Ops-only (financial OFF) was removed; use Manager for non-finance '
            'approval / OB MIS. Ignored for other roles.'
        ),
    )
    shahtaj_is_distributor = fields.Boolean(
        string='Is Distributor',
        compute='_compute_shahtaj_is_distributor',
        store=True,
        index=True,
    )
    shahtaj_is_manager = fields.Boolean(
        string='Is Manager',
        compute='_compute_shahtaj_is_manager',
        store=True,
        index=True,
        help='Stored flag for user-form UI (custom frontend toggle visibility).',
    )
    shahtaj_is_kpo = fields.Boolean(
        string='Is KPO',
        compute='_compute_shahtaj_is_kpo',
        store=True,
        index=True,
        help='Stored flag for user-form UI (custom frontend toggle visibility).',
    )
    shahtaj_is_warehouse = fields.Boolean(
        string='Is Warehouse Incharge',
        compute='_compute_shahtaj_is_warehouse',
        store=True,
        index=True,
        help='Stored flag for user-form UI (custom frontend toggle visibility).',
    )
    shahtaj_is_manufacturer = fields.Boolean(
        string='Is Manufacturer',
        compute='_compute_shahtaj_is_manufacturer',
        store=True,
        index=True,
        help='Stored flag for user-form UI (custom frontend toggle visibility).',
    )

    # Same pattern as sale_stock.property_warehouse_id: res.users form fields must be
    # listed here or the web client can receive arch without field metadata.
    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + [
            'shahtaj_custom_frontend',
            'shahtaj_distributor_financial_access',
            'shahtaj_is_distributor',
            'shahtaj_is_manager',
            'shahtaj_is_kpo',
            'shahtaj_is_warehouse',
            'shahtaj_is_manufacturer',
        ]

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + [
            'shahtaj_custom_frontend',
        ]

    @api.depends('group_ids')
    def _compute_shahtaj_is_distributor(self):
        for user in self:
            user.shahtaj_is_distributor = user.has_group(
                'shahtaj_oil.group_shahtaj_distributor'
            )

    @api.depends('group_ids')
    def _compute_shahtaj_is_manager(self):
        for user in self:
            user.shahtaj_is_manager = user.has_group(
                'shahtaj_oil.group_shahtaj_manager'
            )

    @api.depends('group_ids')
    def _compute_shahtaj_is_kpo(self):
        for user in self:
            user.shahtaj_is_kpo = user.has_group(
                'shahtaj_oil.group_shahtaj_kpo'
            )

    @api.depends('group_ids')
    def _compute_shahtaj_is_warehouse(self):
        for user in self:
            user.shahtaj_is_warehouse = user.has_group(
                'shahtaj_oil.group_shahtaj_warehouse'
            )

    @api.depends('group_ids')
    def _compute_shahtaj_is_manufacturer(self):
        for user in self:
            user.shahtaj_is_manufacturer = user.has_group(
                'shahtaj_oil.group_shahtaj_manufacturer'
            )

    def _shahtaj_can_use_custom_frontend(self):
        """True for web portal roles that may use the custom/native UI toggle."""
        self.ensure_one()
        if self.has_group('shahtaj_oil.group_shahtaj_order_booker'):
            return False
        if self.has_group('shahtaj_oil.group_shahtaj_delivery_man'):
            return False
        return (
            self.has_group('shahtaj_oil.group_shahtaj_manufacturer')
            or self.has_group('shahtaj_oil.group_shahtaj_distributor')
            or self.has_group('shahtaj_oil.group_shahtaj_manager')
            or self.has_group('shahtaj_oil.group_shahtaj_kpo')
            or self.has_group('shahtaj_oil.group_shahtaj_warehouse')
        )

    def _shahtaj_can_manage_dm_stock(self):
        """Office desks that may open Today Load / Van Transfer for another DM."""
        self.ensure_one()
        return (
            self.has_group('shahtaj_oil.group_shahtaj_office_ops')
            or self.has_group('shahtaj_oil.group_shahtaj_warehouse')
            or self.has_group('shahtaj_oil.group_shahtaj_native_distributor_ui')
        )

    def _shahtaj_can_manage_dm_ops(self):
        """Office desks that may plan/assign/load/return DM jobs (not wallet).

        Dist/Manager (office_ops / native_distributor_ui) and Warehouse Incharge.
        KPO is intentionally excluded — wallet/print only.
        """
        self.ensure_one()
        return (
            self.has_group('shahtaj_oil.group_shahtaj_office_ops')
            or self.has_group('shahtaj_oil.group_shahtaj_warehouse')
            or self.has_group('shahtaj_oil.group_shahtaj_native_distributor_ui')
        )

    _SHAHTAJ_USER_FORM_FIELDS = (
        'shahtaj_custom_frontend',
        'shahtaj_distributor_financial_access',
        'shahtaj_is_distributor',
        'shahtaj_is_manager',
        'shahtaj_is_kpo',
        'shahtaj_is_warehouse',
    )

    @api.model
    def get_views(self, views, options=None):
        """Ensure Shahtaj user-form fields are always in models.fields metadata."""
        result = super().get_views(views, options)
        if not any(view_type == 'form' for _view_id, view_type in views):
            return result
        field_defs = (
            result.setdefault('models', {})
            .setdefault('res.users', {})
            .setdefault('fields', {})
        )
        for fname in self._SHAHTAJ_USER_FORM_FIELDS:
            if fname not in self._fields:
                continue
            if fname in field_defs:
                continue
            meta = self.fields_get([fname]).get(fname)
            if not meta:
                field = self._fields[fname]
                meta = {
                    'name': fname,
                    'type': field.type,
                    'string': field.string,
                    'help': field.help or '',
                    'readonly': bool(field.readonly),
                    'required': bool(field.required),
                    'searchable': True,
                    'sortable': bool(field.store),
                    'store': bool(field.store),
                    'groupable': bool(field.store),
                    'change_default': False,
                }
            field_defs[fname] = meta
        return result


    @api.constrains('shahtaj_custom_frontend', 'shahtaj_distributor_financial_access', 'group_ids')
    def _check_shahtaj_custom_frontend_role(self):
        dist_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_distributor',
            raise_if_not_found=False,
        )
        for user in self:
            if user.shahtaj_custom_frontend and not user._shahtaj_can_use_custom_frontend():
                raise ValidationError(_(
                    'Custom frontend can only be enabled for web portal roles '
                    '(Manufacturer, Distributor, Manager, KPO, Warehouse Incharge). '
                    'Order Booker and Delivery Man stay on native / app access.'
                ))
            if (
                user.shahtaj_distributor_financial_access
                and dist_group
                and dist_group not in user.group_ids
            ):
                raise ValidationError(_(
                    'Financial access can only be enabled for users with the '
                    'Distributor role.'
                ))

    def _shahtaj_vals_include_group(self, vals, xmlid):
        """True if vals['group_ids'] commands assign the given group."""
        group = self.env.ref(xmlid, raise_if_not_found=False)
        if not group:
            return False
        commands = vals.get('group_ids') or []
        assigned = set()
        for cmd in commands:
            if not cmd:
                continue
            code = cmd[0]
            if code == 6:
                assigned = set(cmd[2] or [])
            elif code == 4:
                assigned.add(cmd[1])
            elif code == 3:
                assigned.discard(cmd[1])
            elif code == 5:
                assigned.clear()
            elif code == 1 and len(cmd) > 1:
                assigned.add(cmd[1])
        return group.id in assigned

    def _shahtaj_vals_can_use_custom_frontend(self, vals):
        """Portal-capable role in vals (HQ / Dist / Manager / KPO / Warehouse). OB/DM never."""
        if self._shahtaj_vals_include_group(
            vals, 'shahtaj_oil.group_shahtaj_order_booker',
        ) or self._shahtaj_vals_include_group(
            vals, 'shahtaj_oil.group_shahtaj_delivery_man',
        ):
            return False
        return (
            self._shahtaj_vals_include_group(
                vals, 'shahtaj_oil.group_shahtaj_manufacturer',
            )
            or self._shahtaj_vals_include_group(
                vals, 'shahtaj_oil.group_shahtaj_distributor',
            )
            or self._shahtaj_vals_include_group(
                vals, 'shahtaj_oil.group_shahtaj_manager',
            )
            or self._shahtaj_vals_include_group(
                vals, 'shahtaj_oil.group_shahtaj_kpo',
            )
            or self._shahtaj_vals_include_group(
                vals, 'shahtaj_oil.group_shahtaj_warehouse',
            )
        )

    @api.model_create_multi
    def create(self, vals_list):
        """Portal toggle for Dist/Manager/KPO; financial Dist-only; OB/DM always off."""
        prepared = []
        for vals in vals_list:
            vals = dict(vals)
            if vals.get('login'):
                vals['login'] = self._shahtaj_normalize_login(vals.get('login'))
            is_distributor = self._shahtaj_vals_include_group(
                vals, 'shahtaj_oil.group_shahtaj_distributor',
            )
            can_custom = self._shahtaj_vals_can_use_custom_frontend(vals)
            if not can_custom:
                vals['shahtaj_custom_frontend'] = False
            if not is_distributor:
                vals['shahtaj_distributor_financial_access'] = False
            else:
                # Distributor always has financial access (ops-only Dist removed).
                vals['shahtaj_distributor_financial_access'] = True
            if self._shahtaj_vals_include_group(
                vals, 'shahtaj_oil.group_shahtaj_order_booker',
            ) or self._shahtaj_vals_include_group(
                vals, 'shahtaj_oil.group_shahtaj_delivery_man',
            ):
                vals['tz'] = 'Asia/Karachi'
                pakistan = self.env.ref('base.pk', raise_if_not_found=False)
                if pakistan:
                    vals['country_id'] = pakistan.id
            is_desk = (
                self._shahtaj_vals_include_group(vals, 'shahtaj_oil.group_shahtaj_kpo')
                or self._shahtaj_vals_include_group(vals, 'shahtaj_oil.group_shahtaj_warehouse')
            )
            if is_desk and self.env.company.shahtaj_is_distributor_company:
                vals['company_id'] = self.env.company.id
                vals['company_ids'] = [(6, 0, [self.env.company.id])]
            prepared.append(vals)
        users = super().create(prepared)
        users._sync_shahtaj_ui_groups()
        users._sync_shahtaj_financial_group()
        users._shahtaj_ensure_new_dm_van_locations()
        users._shahtaj_ensure_hq_distributor_company_links()
        users._shahtaj_bind_desk_users_to_distributor_company()
        users._shahtaj_stamp_distributor_partner_company()
        return users

    def _shahtaj_is_desk_user(self):
        self.ensure_one()
        return (
            self.has_group('shahtaj_oil.group_shahtaj_kpo')
            or self.has_group('shahtaj_oil.group_shahtaj_warehouse')
        ) and not (
            self.has_group('base.group_system')
            or self.has_group('shahtaj_oil.group_shahtaj_manufacturer')
            or self.has_group('shahtaj_oil.group_shahtaj_distributor')
        )

    def _shahtaj_desk_distributor_company(self):
        """Find the Dist tenant for a KPO / Warehouse user without guessing across tenants."""
        self.ensure_one()
        if self.company_id.shahtaj_is_distributor_company:
            return self.company_id
        dist_companies = self.company_ids.filtered('shahtaj_is_distributor_company')
        if len(dist_companies) == 1:
            return dist_companies
        creator_company = self.create_uid.company_id
        if creator_company.shahtaj_is_distributor_company:
            return creator_company
        if self.env.company.shahtaj_is_distributor_company:
            return self.env.company
        login = (self.login or '').lower()
        matches = self.env['res.company'].sudo().search([
            ('shahtaj_is_distributor_company', '=', True),
            ('shahtaj_distributor_code', '!=', False),
        ]).filtered(
            lambda company: company.shahtaj_distributor_code and (
                login.startswith('d' + company.shahtaj_distributor_code.lower())
                or login.startswith('dis' + company.shahtaj_distributor_code.lower())
            )
        )
        return matches if len(matches) == 1 else self.env['res.company']

    def _shahtaj_bind_desk_users_to_distributor_company(self):
        """Keep KPO and Warehouse on one Dist company so their desk stays isolated."""
        if self.env.context.get('shahtaj_skip_desk_company_bind'):
            return
        for user in self.sudo().with_context(active_test=False):
            if not user._shahtaj_is_desk_user():
                continue
            company = user._shahtaj_desk_distributor_company()
            if not company:
                continue
            vals = {}
            if user.company_id != company:
                vals['company_id'] = company.id
            if set(user.company_ids.ids) != {company.id}:
                vals['company_ids'] = [(6, 0, [company.id])]
            if vals:
                user.with_context(
                    shahtaj_skip_ui_sync=True,
                    shahtaj_skip_desk_company_bind=True,
                ).write(vals)

    @api.model
    def _shahtaj_bind_desk_users_to_distributor_company_all(self):
        self.sudo().with_context(active_test=False).search([])._shahtaj_bind_desk_users_to_distributor_company()

    def _shahtaj_stamp_distributor_partner_company(self):
        """Keep Dist staff contacts on the Dist company.

        Odoo 19 leaves a new user partner global when it has no company.
        Dist partner rules then hide that contact, so the user exists but
        does not appear on the distributor staff list.
        """
        for user in self.sudo().with_context(active_test=False):
            company = user.company_id
            partner = user.partner_id
            if (
                not partner
                or not company
                or not company.shahtaj_is_distributor_company
            ):
                continue
            if partner.company_id != company:
                partner.sudo().write({'company_id': company.id})

    def _shahtaj_ensure_new_dm_van_locations(self):
        """New Dist DMs get a van under their own distributor warehouse."""
        Delivery = self.env['shahtaj.dm.delivery'].sudo()
        for user in self:
            company = user.company_id.sudo()
            if not user.shahtaj_is_delivery_man or not company.shahtaj_is_distributor_company:
                continue
            company._shahtaj_ensure_distributor_essentials()
            Delivery.with_company(company)._ensure_van_location_for_dm(user)

    def _shahtaj_split_managed_staff(self):
        """Return (managed_staff, other_users) — bookers + delivery men."""
        booker_group = self.env.ref('shahtaj_oil.group_shahtaj_order_booker')
        dm_group = self.env.ref('shahtaj_oil.group_shahtaj_delivery_man')
        targets = self.with_context(active_test=False)
        managed = targets.filtered(
            lambda user: booker_group in user.sudo().group_ids
            or dm_group in user.sudo().group_ids
        )
        return managed, targets - managed

    def _shahtaj_split_managed_bookers(self):
        """Return (booker_users, other_users) for the current distributor context."""
        booker_group = self.env.ref('shahtaj_oil.group_shahtaj_order_booker')
        targets = self.with_context(active_test=False)
        bookers = targets.filtered(
            lambda user: booker_group in user.sudo().group_ids
        )
        return bookers, targets - bookers

    def check_access(self, operation):
        """Let distributors run booker/delivery-man actions on read-only res.users forms."""
        if (
            operation == 'write'
            and not self.env.su
            and self.env.user.has_group('shahtaj_oil.group_shahtaj_office_ops')
        ):
            managed, others = self._shahtaj_split_managed_staff()
            if managed and not others:
                return super(ResUsers, managed).check_access('read')
        return super().check_access(operation)

    @api.model
    def _shahtaj_normalize_login(self, login):
        return (login or '').strip()

    @api.model
    def _shahtaj_login_conflict(self, login, exclude_ids=None):
        """Return one user whose login matches ignoring case and surrounding spaces."""
        login = self._shahtaj_normalize_login(login)
        if not login:
            return self.browse()
        exclude_ids = [int(user_id) for user_id in (exclude_ids or []) if user_id]
        query = """
            SELECT id
              FROM res_users
             WHERE lower(btrim(COALESCE(login, ''))) = lower(%s)
        """
        params = [login]
        if exclude_ids:
            query += " AND id NOT IN %s"
            params.append(tuple(exclude_ids))
        query += " LIMIT 1"
        self.env.cr.execute(query, params)
        row = self.env.cr.fetchone()
        return self.sudo().with_context(active_test=False).browse(row[0]) if row else self.browse()

    @api.constrains('login')
    def _check_shahtaj_login_case_insensitive(self):
        for user in self:
            login = self._shahtaj_normalize_login(user.login)
            if not login:
                continue
            conflict = self._shahtaj_login_conflict(login, exclude_ids=user.ids)
            if conflict:
                raise ValidationError(_(
                    'Login "%(login)s" is already used.',
                    login=user.login,
                ))

    def write(self, vals):
        if vals.get('login'):
            vals = dict(vals, login=self._shahtaj_normalize_login(vals.get('login')))
        if self.env.context.get('shahtaj_skip_ui_sync'):
            res = super().write(vals)
            if 'company_id' in vals:
                self._shahtaj_stamp_distributor_partner_company()
            return res

        # Distributors manage order bookers / delivery men with sudo.
        if (
            not self.env.su
            and self.env.user.has_group('shahtaj_oil.group_shahtaj_office_ops')
        ):
            managed, others = self._shahtaj_split_managed_staff()
            bookers = managed  # keep variable name for rest of method
            if bookers:
                res = super(ResUsers, bookers.sudo()).write(vals)
                if others:
                    res = super(ResUsers, others).write(vals) and res
                if {'shahtaj_custom_frontend', 'shahtaj_distributor_financial_access', 'group_ids'} & set(vals):
                    self._sync_shahtaj_ui_groups()
                    self._sync_shahtaj_financial_group()
                self._shahtaj_ensure_hq_distributor_company_links()
                self._shahtaj_bind_desk_users_to_distributor_company()
                self._shahtaj_stamp_distributor_partner_company()
                return res

        res = super().write(vals)
        if {'shahtaj_custom_frontend', 'shahtaj_distributor_financial_access', 'group_ids'} & set(vals):
            # Distributors always keep financial access (ops-only Dist removed).
            dists = self.filtered(
                lambda u: u.has_group('shahtaj_oil.group_shahtaj_distributor')
                and not u.shahtaj_distributor_financial_access
            )
            if dists:
                dists.with_context(shahtaj_skip_ui_sync=True).write({
                    'shahtaj_distributor_financial_access': True,
                })
            self._sync_shahtaj_ui_groups()
            self._sync_shahtaj_financial_group()
        if 'group_ids' in vals:
            self._shahtaj_ensure_hq_distributor_company_links()
        if {'group_ids', 'company_id', 'company_ids', 'login'} & set(vals):
            self._shahtaj_bind_desk_users_to_distributor_company()
        self._shahtaj_stamp_distributor_partner_company()
        return res

    def _shahtaj_ensure_hq_distributor_company_links(self):
        """New Settings / Manufacturer users must receive every active Dist."""
        hq_users = self.sudo().filtered(
            lambda user: user.has_group('base.group_system')
            or user.has_group('shahtaj_oil.group_shahtaj_manufacturer')
        )
        if hq_users:
            self.env['res.company']._shahtaj_link_hq_managers_to_all_distributors()

    def _shahtaj_write_group_ids(self, current_ids, desired_ids):
        """Add/remove groups without replacing the full set.

        A (6, 0, ids) write on res.users in Odoo 19 can drop the Distributor
        role when another Shahtaj privilege group is present (Financial Access
        used to share that privilege). Custom portal then fails the constraint
        'Custom Distributor Portal can only be enabled for users with the
        Distributor role.'
        """
        self.ensure_one()
        to_add = desired_ids - current_ids
        to_remove = current_ids - desired_ids
        if not to_add and not to_remove:
            return
        commands = [(4, gid) for gid in to_add] + [(3, gid) for gid in to_remove]
        self.with_context(shahtaj_skip_ui_sync=True).write({
            'group_ids': commands,
        })

    def _sync_shahtaj_ui_groups(self):
        """Assign technical UI groups from roles + shahtaj_custom_frontend.

        Distributor:
        - custom ON → custom_portal_user
        - custom OFF → native_distributor_ui + native_apps
        Manager (distinct role; Shop Accounting trimmed):
        - custom ON → custom_portal_user
        - custom OFF → native_manager_ui + native_apps
          (shop_trading, not full finance statements pack)
        KPO (distinct role; narrow desk menus + kpo_acl):
        - custom ON → custom_portal_user
        - custom OFF → native_kpo_ui (ui_pack_kpo + shop_trading)
        - Never Dist office_ops / financial / native_apps; ACL = kpo_acl only
        Warehouse (distinct role; load/stock desk + warehouse_acl):
        - custom ON → custom_portal_user
        - custom OFF → native_warehouse_ui (ui_pack_warehouse)
        - Never Dist office_ops / financial / native_apps / kpo_acl; ACL = warehouse_acl
        Manufacturer / HQ (not Dist office):
        - custom ON → custom_portal_user (HQ portal: Dist companies + catalog)
        - custom OFF → native_manufacturer_ui; Products menus use manufacturer group
        - Strips ui_pack_catalog so Inventory / Add Stock stay Dist-only
        - Keeps stock.group_stock_user (ACL for Product List qty; not Inventory menus)
        - Does not receive Dist native_*_ui / native_apps
        """
        custom_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_custom_portal_user',
            raise_if_not_found=False,
        )
        native_ui_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_native_distributor_ui',
            raise_if_not_found=False,
        )
        native_manager_ui = self.env.ref(
            'shahtaj_oil.group_shahtaj_native_manager_ui',
            raise_if_not_found=False,
        )
        native_kpo_ui = self.env.ref(
            'shahtaj_oil.group_shahtaj_native_kpo_ui',
            raise_if_not_found=False,
        )
        native_warehouse_ui = self.env.ref(
            'shahtaj_oil.group_shahtaj_native_warehouse_ui',
            raise_if_not_found=False,
        )
        native_manufacturer_ui = self.env.ref(
            'shahtaj_oil.group_shahtaj_native_manufacturer_ui',
            raise_if_not_found=False,
        )
        manufacturer_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_manufacturer',
            raise_if_not_found=False,
        )
        native_apps_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_distributor_native_apps',
            raise_if_not_found=False,
        )
        dist_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_distributor',
            raise_if_not_found=False,
        )
        manager_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_manager',
            raise_if_not_found=False,
        )
        kpo_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_kpo',
            raise_if_not_found=False,
        )
        warehouse_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_warehouse',
            raise_if_not_found=False,
        )
        finance_pack = self.env.ref(
            'shahtaj_oil.group_shahtaj_ui_pack_finance',
            raise_if_not_found=False,
        )
        shop_trading_pack = self.env.ref(
            'shahtaj_oil.group_shahtaj_ui_pack_shop_trading',
            raise_if_not_found=False,
        )
        if not all([custom_group, native_ui_group, native_apps_group, dist_group]):
            return

        for user in self.sudo():
            is_distributor = dist_group in user.group_ids
            is_manager = bool(manager_group and manager_group in user.group_ids)
            is_kpo = bool(kpo_group and kpo_group in user.group_ids)
            is_warehouse = bool(
                warehouse_group and warehouse_group in user.group_ids
            )
            is_manufacturer = bool(
                manufacturer_group and manufacturer_group in user.group_ids
            )
            is_office_native = (
                is_distributor or is_manager or is_kpo or is_warehouse
            )
            commands = []

            def _strip_other_native_uis(cmds):
                if native_manager_ui:
                    cmds.append((3, native_manager_ui.id))
                if native_kpo_ui:
                    cmds.append((3, native_kpo_ui.id))
                if native_warehouse_ui:
                    cmds.append((3, native_warehouse_ui.id))
                # Dist/Manager/KPO/WH desks must not keep HQ catalog native UI.
                if native_manufacturer_ui and not is_manufacturer:
                    cmds.append((3, native_manufacturer_ui.id))
                return cmds

            if is_office_native and user.shahtaj_custom_frontend:
                commands = [
                    (4, custom_group.id),
                    (3, native_ui_group.id),
                ]
                commands = _strip_other_native_uis(commands)
            elif is_distributor:
                commands = [
                    (3, custom_group.id),
                    (4, native_ui_group.id),
                ]
                commands = _strip_other_native_uis(commands)
            elif is_manager and native_manager_ui:
                commands = [
                    (3, custom_group.id),
                    (3, native_ui_group.id),
                    (4, native_manager_ui.id),
                ]
                if native_kpo_ui:
                    commands.append((3, native_kpo_ui.id))
                if native_warehouse_ui:
                    commands.append((3, native_warehouse_ui.id))
                if native_manufacturer_ui and not is_manufacturer:
                    commands.append((3, native_manufacturer_ui.id))
                # Drop Dist-only finance menus if left from an earlier full mirror.
                if finance_pack:
                    commands.append((3, finance_pack.id))
                if shop_trading_pack:
                    commands.append((4, shop_trading_pack.id))
            elif is_kpo and native_kpo_ui:
                commands = [
                    (3, custom_group.id),
                    (3, native_ui_group.id),
                    (4, native_kpo_ui.id),
                ]
                if native_manager_ui:
                    commands.append((3, native_manager_ui.id))
                if native_warehouse_ui:
                    commands.append((3, native_warehouse_ui.id))
                if native_manufacturer_ui and not is_manufacturer:
                    commands.append((3, native_manufacturer_ui.id))
                # Drop leftover Dist packs from earlier full KPO mirror.
                for xmlid in (
                    'shahtaj_oil.group_shahtaj_ui_pack_ob_ops',
                    'shahtaj_oil.group_shahtaj_ui_pack_dm_ops',
                    'shahtaj_oil.group_shahtaj_ui_pack_finance',
                    'shahtaj_oil.group_shahtaj_ui_pack_catalog',
                    'shahtaj_oil.group_shahtaj_ui_pack_field_reports',
                    'shahtaj_oil.group_shahtaj_ui_pack_staff_admin',
                    'shahtaj_oil.group_shahtaj_ui_pack_warehouse',
                ):
                    pack = self.env.ref(xmlid, raise_if_not_found=False)
                    if pack:
                        commands.append((3, pack.id))
                kpo_pack = self.env.ref(
                    'shahtaj_oil.group_shahtaj_ui_pack_kpo',
                    raise_if_not_found=False,
                )
                if kpo_pack:
                    commands.append((4, kpo_pack.id))
                if shop_trading_pack:
                    commands.append((4, shop_trading_pack.id))
                # KPO ACL only — strip Dist ACL / apps / approver leftovers.
                for xmlid in (
                    'shahtaj_oil.group_shahtaj_order_approver',
                    'shahtaj_oil.group_shahtaj_office_ops',
                    'shahtaj_oil.group_shahtaj_distributor_financial',
                    'shahtaj_oil.group_shahtaj_distributor_native_apps',
                    'shahtaj_oil.group_shahtaj_warehouse_acl',
                ):
                    g = self.env.ref(xmlid, raise_if_not_found=False)
                    if g:
                        commands.append((3, g.id))
                kpo_acl = self.env.ref(
                    'shahtaj_oil.group_shahtaj_kpo_acl',
                    raise_if_not_found=False,
                )
                if kpo_acl:
                    commands.append((4, kpo_acl.id))
                # Needed for vendor bill form fields (groups=account_invoice|readonly).
                account_invoice = self.env.ref(
                    'account.group_account_invoice',
                    raise_if_not_found=False,
                )
                if account_invoice:
                    commands.append((4, account_invoice.id))
            elif is_warehouse and native_warehouse_ui:
                commands = [
                    (3, custom_group.id),
                    (3, native_ui_group.id),
                    (4, native_warehouse_ui.id),
                ]
                if native_manager_ui:
                    commands.append((3, native_manager_ui.id))
                if native_kpo_ui:
                    commands.append((3, native_kpo_ui.id))
                if native_manufacturer_ui and not is_manufacturer:
                    commands.append((3, native_manufacturer_ui.id))
                for xmlid in (
                    'shahtaj_oil.group_shahtaj_ui_pack_ob_ops',
                    'shahtaj_oil.group_shahtaj_ui_pack_dm_ops',
                    'shahtaj_oil.group_shahtaj_ui_pack_shop_trading',
                    'shahtaj_oil.group_shahtaj_ui_pack_finance',
                    'shahtaj_oil.group_shahtaj_ui_pack_catalog',
                    'shahtaj_oil.group_shahtaj_ui_pack_field_reports',
                    'shahtaj_oil.group_shahtaj_ui_pack_staff_admin',
                    'shahtaj_oil.group_shahtaj_ui_pack_kpo',
                ):
                    pack = self.env.ref(xmlid, raise_if_not_found=False)
                    if pack:
                        commands.append((3, pack.id))
                wh_pack = self.env.ref(
                    'shahtaj_oil.group_shahtaj_ui_pack_warehouse',
                    raise_if_not_found=False,
                )
                if wh_pack:
                    commands.append((4, wh_pack.id))
                for xmlid in (
                    'shahtaj_oil.group_shahtaj_order_approver',
                    'shahtaj_oil.group_shahtaj_office_ops',
                    'shahtaj_oil.group_shahtaj_distributor_financial',
                    'shahtaj_oil.group_shahtaj_distributor_native_apps',
                    'shahtaj_oil.group_shahtaj_kpo_acl',
                ):
                    g = self.env.ref(xmlid, raise_if_not_found=False)
                    if g:
                        commands.append((3, g.id))
                warehouse_acl = self.env.ref(
                    'shahtaj_oil.group_shahtaj_warehouse_acl',
                    raise_if_not_found=False,
                )
                if warehouse_acl:
                    commands.append((4, warehouse_acl.id))

            # KPO / Warehouse must never keep Order Approver (Approve/Reject UI).
            if is_kpo or is_warehouse:
                order_approver = self.env.ref(
                    'shahtaj_oil.group_shahtaj_order_approver',
                    raise_if_not_found=False,
                )
                if order_approver:
                    commands.append((3, order_approver.id))

            if is_distributor or is_manager:
                commands.append((4, native_apps_group.id))
            elif is_kpo or is_warehouse:
                # Narrow ACL only — never Dist native_apps.
                commands.append((3, native_apps_group.id))
            elif is_manufacturer and not is_office_native:
                # HQ: portal toggle, never Dist native apps / Dist UI packs.
                commands.append((3, native_apps_group.id))
                commands.append((3, native_ui_group.id))
                if native_manager_ui:
                    commands.append((3, native_manager_ui.id))
                if native_kpo_ui:
                    commands.append((3, native_kpo_ui.id))
                if native_warehouse_ui:
                    commands.append((3, native_warehouse_ui.id))
                if user.shahtaj_custom_frontend:
                    commands.append((4, custom_group.id))
                    # Portal replaces native HQ menus while custom is ON.
                    if native_manufacturer_ui:
                        commands.append((3, native_manufacturer_ui.id))
                else:
                    commands.append((3, custom_group.id))
                    if native_manufacturer_ui:
                        commands.append((4, native_manufacturer_ui.id))
                catalog_pack = self.env.ref(
                    'shahtaj_oil.group_shahtaj_ui_pack_catalog',
                    raise_if_not_found=False,
                )
                if catalog_pack:
                    commands.append((3, catalog_pack.id))
                if user.shahtaj_distributor_financial_access:
                    user.with_context(shahtaj_skip_ui_sync=True).write({
                        'shahtaj_distributor_financial_access': False,
                    })
            else:
                if user.shahtaj_distributor_financial_access:
                    user.with_context(shahtaj_skip_ui_sync=True).write({
                        'shahtaj_distributor_financial_access': False,
                    })
                if user.shahtaj_custom_frontend:
                    user.with_context(shahtaj_skip_ui_sync=True).write({
                        'shahtaj_custom_frontend': False,
                    })
                commands = [
                    (3, custom_group.id),
                    (3, native_ui_group.id),
                    (3, native_apps_group.id),
                ]
                if native_manager_ui:
                    commands.append((3, native_manager_ui.id))
                if native_kpo_ui:
                    commands.append((3, native_kpo_ui.id))
                if native_warehouse_ui:
                    commands.append((3, native_warehouse_ui.id))
                if native_manufacturer_ui:
                    commands.append((3, native_manufacturer_ui.id))

            group_ids = set(user.group_ids.ids)
            desired = set(group_ids)
            for cmd in commands:
                if cmd[0] == 4:
                    desired.add(cmd[1])
                elif cmd[0] == 3:
                    desired.discard(cmd[1])
            user_group = self.env.ref('base.group_user', raise_if_not_found=False)
            protected = {
                dist_group.id,
                custom_group.id,
                native_ui_group.id,
            }
            if manager_group:
                protected.add(manager_group.id)
            if native_manager_ui:
                protected.add(native_manager_ui.id)
            if kpo_group:
                protected.add(kpo_group.id)
            if native_kpo_ui:
                protected.add(native_kpo_ui.id)
            if warehouse_group:
                protected.add(warehouse_group.id)
            if native_warehouse_ui:
                protected.add(native_warehouse_ui.id)
            if manufacturer_group:
                protected.add(manufacturer_group.id)
            if native_manufacturer_ui:
                protected.add(native_manufacturer_ui.id)
            # Do not protect catalog pack for HQ — sync strips it so Inventory stays hidden.
            stock_user = self.env.ref(
                'stock.group_stock_user', raise_if_not_found=False,
            )
            if stock_user and is_manufacturer:
                protected.add(stock_user.id)
            kpo_pack = self.env.ref(
                'shahtaj_oil.group_shahtaj_ui_pack_kpo',
                raise_if_not_found=False,
            )
            if kpo_pack:
                protected.add(kpo_pack.id)
            kpo_acl = self.env.ref(
                'shahtaj_oil.group_shahtaj_kpo_acl',
                raise_if_not_found=False,
            )
            if kpo_acl:
                protected.add(kpo_acl.id)
            wh_pack = self.env.ref(
                'shahtaj_oil.group_shahtaj_ui_pack_warehouse',
                raise_if_not_found=False,
            )
            if wh_pack:
                protected.add(wh_pack.id)
            warehouse_acl = self.env.ref(
                'shahtaj_oil.group_shahtaj_warehouse_acl',
                raise_if_not_found=False,
            )
            if warehouse_acl:
                protected.add(warehouse_acl.id)
            if finance_pack:
                protected.add(finance_pack.id)
            if shop_trading_pack:
                protected.add(shop_trading_pack.id)
            office_ops = self.env.ref(
                'shahtaj_oil.group_shahtaj_office_ops',
                raise_if_not_found=False,
            )
            if office_ops and not is_kpo and not is_warehouse:
                protected.add(office_ops.id)
            financial_group = self.env.ref(
                'shahtaj_oil.group_shahtaj_distributor_financial',
                raise_if_not_found=False,
            )
            if financial_group and not is_kpo and not is_warehouse:
                protected.add(financial_group.id)
            if user_group:
                protected.add(user_group.id)
            app_ids = set(native_apps_group.all_implied_ids.ids)
            app_ids.add(native_apps_group.id)
            app_ids -= protected
            if native_apps_group.id in desired:
                desired.update(app_ids)
            else:
                desired.difference_update(app_ids)
            # Extra strip for KPO / Warehouse: Dist ACL leftovers + apps.
            if is_kpo:
                if office_ops:
                    desired.discard(office_ops.id)
                if financial_group:
                    desired.discard(financial_group.id)
                desired.difference_update(app_ids)
                desired.discard(native_apps_group.id)
                if warehouse_acl:
                    desired.discard(warehouse_acl.id)
                if kpo_acl:
                    desired.add(kpo_acl.id)
                # Vendor bills / Pay need invoice-group fields on account.move
                # (invoice_has_outstanding, payment widgets, …). Keep this without
                # Dist native_apps (Purchase/Sales/Stock managers stay stripped).
                account_invoice = self.env.ref(
                    'account.group_account_invoice',
                    raise_if_not_found=False,
                )
                if account_invoice:
                    desired.add(account_invoice.id)
            if is_warehouse:
                if office_ops:
                    desired.discard(office_ops.id)
                if financial_group:
                    desired.discard(financial_group.id)
                desired.difference_update(app_ids)
                desired.discard(native_apps_group.id)
                if kpo_acl:
                    desired.discard(kpo_acl.id)
                if warehouse_acl:
                    desired.add(warehouse_acl.id)
            user._shahtaj_write_group_ids(group_ids, desired)

    def _sync_shahtaj_financial_group(self):
        """Financial ACL group: Dist (always) and Manager (temporary). Not KPO/Warehouse."""
        financial_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_distributor_financial',
            raise_if_not_found=False,
        )
        dist_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_distributor',
            raise_if_not_found=False,
        )
        manager_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_manager',
            raise_if_not_found=False,
        )
        kpo_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_kpo',
            raise_if_not_found=False,
        )
        warehouse_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_warehouse',
            raise_if_not_found=False,
        )
        if not financial_group or not dist_group:
            return

        for user in self.sudo():
            group_ids = set(user.group_ids.ids)
            desired = set(group_ids)
            is_distributor = dist_group.id in desired
            is_manager = bool(manager_group and manager_group.id in desired)
            is_kpo = bool(kpo_group and kpo_group.id in desired)
            is_warehouse = bool(warehouse_group and warehouse_group.id in desired)
            if is_kpo or is_warehouse:
                desired.discard(financial_group.id)
            elif is_distributor or is_manager:
                if is_distributor and not user.shahtaj_distributor_financial_access:
                    user.with_context(shahtaj_skip_ui_sync=True).write({
                        'shahtaj_distributor_financial_access': True,
                    })
                desired.add(financial_group.id)
            else:
                desired.discard(financial_group.id)
            user._shahtaj_write_group_ids(group_ids, desired)

    @api.model
    def _shahtaj_run_setup_checks(self):
        """Called from data/shahtaj_user_access_sync.xml on every module upgrade."""
        from ..setup import run_all_setup_checks
        run_all_setup_checks(self.env)

    @api.model
    def _shahtaj_fix_financial_group_privilege(self):
        """Financial Access must not share the Shahtaj role privilege."""
        group = self.env.ref(
            'shahtaj_oil.group_shahtaj_distributor_financial',
            raise_if_not_found=False,
        )
        if group and group.privilege_id:
            group.sudo().write({'privilege_id': False})

    @api.model
    def _shahtaj_fix_kpo_group_implies(self):
        """KPO implies only Internal User + kpo_acl (strip stale Dist/approver links)."""
        kpo = self.env.ref('shahtaj_oil.group_shahtaj_kpo', raise_if_not_found=False)
        kpo_acl = self.env.ref(
            'shahtaj_oil.group_shahtaj_kpo_acl',
            raise_if_not_found=False,
        )
        user_group = self.env.ref('base.group_user', raise_if_not_found=False)
        if not kpo:
            return
        strip_xmlids = (
            'shahtaj_oil.group_shahtaj_order_approver',
            'shahtaj_oil.group_shahtaj_office_ops',
            'shahtaj_oil.group_shahtaj_distributor_financial',
            'shahtaj_oil.group_shahtaj_distributor_native_apps',
            'shahtaj_oil.group_shahtaj_warehouse_acl',
        )
        commands = []
        for xmlid in strip_xmlids:
            g = self.env.ref(xmlid, raise_if_not_found=False)
            if g and g in kpo.implied_ids:
                commands.append((3, g.id))
        keep = []
        if user_group:
            keep.append(user_group.id)
        if kpo_acl:
            keep.append(kpo_acl.id)
        if keep:
            # Force exact imply set so upgrades cannot leave Dist ACL on KPO.
            commands = [(6, 0, keep)]
        if commands:
            kpo.sudo().write({'implied_ids': commands})

    @api.model
    def _shahtaj_fix_warehouse_group_implies(self):
        """Warehouse implies only Internal User + warehouse_acl."""
        warehouse = self.env.ref(
            'shahtaj_oil.group_shahtaj_warehouse',
            raise_if_not_found=False,
        )
        warehouse_acl = self.env.ref(
            'shahtaj_oil.group_shahtaj_warehouse_acl',
            raise_if_not_found=False,
        )
        user_group = self.env.ref('base.group_user', raise_if_not_found=False)
        if not warehouse:
            return
        keep = []
        if user_group:
            keep.append(user_group.id)
        if warehouse_acl:
            keep.append(warehouse_acl.id)
        if keep:
            warehouse.sudo().write({'implied_ids': [(6, 0, keep)]})

    @api.model
    def _sync_all_shahtaj_ui_groups(self):
        manager_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_manager',
            raise_if_not_found=False,
        )
        kpo_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_kpo',
            raise_if_not_found=False,
        )
        warehouse_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_warehouse',
            raise_if_not_found=False,
        )
        domain = [
            '|',
            ('shahtaj_is_distributor', '=', True),
            ('shahtaj_custom_frontend', '=', True),
        ]
        if manager_group:
            domain = ['|', ('group_ids', 'in', manager_group.id)] + domain
        if kpo_group:
            domain = ['|', ('group_ids', 'in', kpo_group.id)] + domain
        if warehouse_group:
            domain = ['|', ('group_ids', 'in', warehouse_group.id)] + domain
        users = self.search(domain)
        users._sync_shahtaj_ui_groups()

    @api.model
    def _sync_all_shahtaj_financial_groups(self):
        """Sync financial ACL onto Dist/Manager; strip it from KPO/Warehouse if leftover."""
        manager_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_manager',
            raise_if_not_found=False,
        )
        kpo_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_kpo',
            raise_if_not_found=False,
        )
        warehouse_group = self.env.ref(
            'shahtaj_oil.group_shahtaj_warehouse',
            raise_if_not_found=False,
        )
        domain = [('shahtaj_is_distributor', '=', True)]
        if manager_group:
            domain = ['|', ('group_ids', 'in', manager_group.id)] + domain
        if kpo_group:
            domain = ['|', ('group_ids', 'in', kpo_group.id)] + domain
        if warehouse_group:
            domain = ['|', ('group_ids', 'in', warehouse_group.id)] + domain
        users = self.search(domain)
        users._sync_shahtaj_financial_group()
    @api.model
    def _shahtaj_force_distributor_financial_access(self):
        """Upgrade helper: ops-only Dist removed — every distributor gets financial ON."""
        users = self.with_context(active_test=False).search([
            ('shahtaj_is_distributor', '=', True),
        ])
        if not users:
            return
        need_flag = users.filtered(lambda u: not u.shahtaj_distributor_financial_access)
        if need_flag:
            need_flag.with_context(shahtaj_skip_ui_sync=True).write({
                'shahtaj_distributor_financial_access': True,
            })
        users._sync_shahtaj_financial_group()
        users._sync_shahtaj_ui_groups()

    @api.model
    def _clear_shahtaj_distributor_flags_on_non_distributors(self):
        """Clear invalid flags: financial only on Dist; custom FE only on portal roles."""
        users = self.with_context(active_test=False).search([
            '|',
            ('shahtaj_custom_frontend', '=', True),
            ('shahtaj_distributor_financial_access', '=', True),
        ])
        to_clear_custom = self.env['res.users']
        to_clear_financial = self.env['res.users']
        for user in users:
            if (
                user.shahtaj_custom_frontend
                and not user._shahtaj_can_use_custom_frontend()
            ):
                to_clear_custom |= user
            if (
                user.shahtaj_distributor_financial_access
                and not user.shahtaj_is_distributor
            ):
                to_clear_financial |= user
        touched = to_clear_custom | to_clear_financial
        if not touched:
            return
        for user in touched:
            vals = {}
            if user in to_clear_custom:
                vals['shahtaj_custom_frontend'] = False
            if user in to_clear_financial:
                vals['shahtaj_distributor_financial_access'] = False
            if vals:
                user.with_context(shahtaj_skip_ui_sync=True).write(vals)
        touched._sync_shahtaj_ui_groups()
        touched._sync_shahtaj_financial_group()

    @api.depends('group_ids')
    def _compute_shahtaj_is_order_booker(self):
        """Stored flag used in domains and distributor booker management."""
        for user in self:
            user.shahtaj_is_order_booker = user.has_group(
                'shahtaj_oil.group_shahtaj_order_booker'
            )

    @api.depends('group_ids')
    def _compute_shahtaj_is_delivery_man(self):
        for user in self:
            user.shahtaj_is_delivery_man = user.has_group(
                'shahtaj_oil.group_shahtaj_delivery_man'
            )

    shahtaj_field_role = fields.Char(
        string='Field Role',
        compute='_compute_shahtaj_field_role',
        store=True,
        index=True,
    )

    @api.depends('shahtaj_is_order_booker', 'shahtaj_is_delivery_man')
    def _compute_shahtaj_field_role(self):
        for user in self:
            if user.shahtaj_is_order_booker:
                user.shahtaj_field_role = 'Order Booker'
            elif user.shahtaj_is_delivery_man:
                user.shahtaj_field_role = 'Delivery Man'
            else:
                user.shahtaj_field_role = False

    def _shahtaj_field_distributor_company(self):
        """Return the single Dist company for a field worker, or empty."""
        self.ensure_one()
        user = self.sudo()
        company = user.company_id
        if (
            not company
            or not company.active
            or not company.shahtaj_is_distributor_company
            or set(user.company_ids.ids) != {company.id}
        ):
            return self.env['res.company']
        return company

    def _shahtaj_assert_field_distributor_company(self):
        """Reject field API users who are not on exactly one distributor."""
        self.ensure_one()
        company = self._shahtaj_field_distributor_company()
        if not company:
            raise AccessError(_(
                'This field account is not linked to one distributor company.'
            ))
        return company

    def _register_hook(self):
        # Column must exist before cron/HTTP fetch env.user (all stored fields).
        from odoo.addons.shahtaj_oil.hooks import ensure_res_users_delivery_man_column
        ensure_res_users_delivery_man_column(self.env.cr)
        super()._register_hook()

    def _check_credentials(self, credential, env):
        """Block login when the user's home Dist company is archived."""
        auth_info = super()._check_credentials(credential, env)
        company = self.sudo().company_id
        if (
            company
            and company.shahtaj_is_distributor_company
            and not company.active
        ):
            raise AccessDenied(_(
                'This distributor company is archived. '
                'You cannot log in. Contact the manufacturer / administrator.'
            ))
        return auth_info

    def _compute_shahtaj_dm_stats(self):
        DmDelivery = self.env['shahtaj.dm.delivery']
        today = fields.Date.context_today(self)
        for user in self:
            if not user.shahtaj_is_delivery_man:
                user.shahtaj_assigned_booker_count = 0
                user.shahtaj_pending_delivery_count = 0
                user.shahtaj_dm_job_count = 0
                user.shahtaj_dm_jobs_today_count = 0
                continue
            user.shahtaj_assigned_booker_count = len(user.shahtaj_assigned_booker_ids)
            jobs = DmDelivery.sudo().search([('delivery_man_id', '=', user.id)])
            user.shahtaj_dm_job_count = len(jobs)
            user.shahtaj_pending_delivery_count = len(jobs.filtered(
                lambda j: j.state in ('not_ready', 'ready', 'picked', 'partial')
            ))
            user.shahtaj_dm_jobs_today_count = len(jobs.filtered(
                lambda j: j.scheduled_date == today
            ))

    def _shahtaj_get_van_location(self):
        """Return this delivery man's van transit location, if it exists."""
        self.ensure_one()
        DmDelivery = self.env['shahtaj.dm.delivery'].sudo()
        delivery = DmDelivery.search([
            ('delivery_man_id', '=', self.id),
            ('van_location_id', '!=', False),
        ], order='write_date desc', limit=1)
        if delivery:
            return delivery.van_location_id
        van_parent = self.env['shahtaj.dm.delivery']._shahtaj_van_parent_for_company(
            self.company_id,
        )
        domain = [
            ('name', '=', f'Van - {self.name} [{self.id}]'),
            ('company_id', '=', self.company_id.id),
        ]
        if van_parent:
            domain.append(('location_id', '=', van_parent.id))
        return self.env['stock.location'].sudo().search(domain, limit=1)

    @api.depends(
        'shahtaj_is_delivery_man',
        'shahtaj_dm_job_ids',
        'shahtaj_dm_job_ids.state',
        'shahtaj_dm_job_ids.write_date',
        'shahtaj_dm_job_ids.scheduled_date',
        'shahtaj_dm_job_ids.line_ids.qty_picked',
        'shahtaj_dm_job_ids.line_ids.qty_delivered',
        'shahtaj_dm_job_ids.line_ids.product_id',
        'shahtaj_dm_job_ids.van_location_id',
    )
    def _compute_shahtaj_dm_van_snapshot(self):
        Quant = self.env['stock.quant'].sudo()
        DmDelivery = self.env['shahtaj.dm.delivery'].sudo()
        today = fields.Date.context_today(self)
        empty_html = '<p class="text-muted mb-0">No van stock yet.</p>'
        empty_activity = '<p class="text-muted mb-0">No pick or deliver activity yet.</p>'
        for user in self:
            if not user.shahtaj_is_delivery_man:
                user.shahtaj_van_location_id = False
                user.shahtaj_van_qty_on_hand = 0.0
                user.shahtaj_van_sku_count = 0
                user.shahtaj_dm_on_van_for_shops = 0.0
                user.shahtaj_dm_picked_today = 0.0
                user.shahtaj_dm_delivered_today = 0.0
                user.shahtaj_van_stock_html = False
                user.shahtaj_dm_recent_activity_html = False
                continue

            van = user._shahtaj_get_van_location()
            user.shahtaj_van_location_id = van
            quants = Quant.search([
                ('location_id', '=', van.id),
                ('quantity', '>', 0),
            ]) if van else Quant.browse()
            user.shahtaj_van_qty_on_hand = sum(quants.mapped('quantity'))
            user.shahtaj_van_sku_count = len(quants)

            jobs = DmDelivery.search(
                [('delivery_man_id', '=', user.id)],
                order='write_date desc, id desc',
                limit=30,
            )
            on_van_for_shops = picked_today = delivered_today = 0.0
            activity_rows = []
            for job in jobs:
                job_picked = job_delivered = job_on_van = 0.0
                for line in job.line_ids:
                    on_van = max(line.qty_picked - line.qty_delivered, 0.0)
                    job_picked += line.qty_picked
                    job_delivered += line.qty_delivered
                    job_on_van += on_van
                on_van_for_shops += job_on_van
                if job.scheduled_date == today or (
                    job.write_date and fields.Date.to_date(job.write_date) == today
                ):
                    picked_today += job_picked
                    delivered_today += job_delivered
                if job_picked <= 0 and job_delivered <= 0:
                    continue
                activity_rows.append(
                    '<tr>'
                    f'<td>{job.write_date.strftime("%Y-%m-%d %H:%M") if job.write_date else "—"}</td>'
                    f'<td>{job.sale_order_id.display_name or "—"}</td>'
                    f'<td>{job.partner_id.display_name or "—"}</td>'
                    f'<td class="text-end">{job_picked:g}</td>'
                    f'<td class="text-end">{job_delivered:g}</td>'
                    f'<td class="text-end"><b>{job_on_van:g}</b></td>'
                    f'<td><span class="badge">{dict(job._fields["state"].selection).get(job.state, job.state)}</span></td>'
                    '</tr>'
                )
                if len(activity_rows) >= 12:
                    break

            user.shahtaj_dm_on_van_for_shops = on_van_for_shops
            user.shahtaj_dm_picked_today = picked_today
            user.shahtaj_dm_delivered_today = delivered_today

            if van and quants:
                van_rows = ''.join(
                    f'<tr><td>{q.product_id.display_name}</td>'
                    f'<td class="text-end">{q.quantity:g}</td>'
                    f'<td>{q.product_uom_id.name}</td></tr>'
                    for q in quants
                )
                user.shahtaj_van_stock_html = (
                    f'<p class="mb-2"><b>{van.display_name}</b> — '
                    f'{user.shahtaj_van_sku_count} product(s), '
                    f'{user.shahtaj_van_qty_on_hand:g} total units on van.</p>'
                    '<table class="table table-sm table-striped mb-0">'
                    '<thead><tr><th>Product</th><th class="text-end">On Van</th><th>UoM</th></tr></thead>'
                    f'<tbody>{van_rows}</tbody></table>'
                )
            else:
                user.shahtaj_van_stock_html = empty_html

            if activity_rows:
                user.shahtaj_dm_recent_activity_html = (
                    '<table class="table table-sm table-striped mb-0">'
                    '<thead><tr>'
                    '<th>Updated</th><th>Order</th><th>Shop</th>'
                    '<th class="text-end">Picked</th><th class="text-end">Delivered</th>'
                    '<th class="text-end">On Van</th><th>Stock</th>'
                    '</tr></thead>'
                    f'<tbody>{"".join(activity_rows)}</tbody></table>'
                )
            else:
                user.shahtaj_dm_recent_activity_html = empty_activity

    @api.depends(
        'shahtaj_is_delivery_man',
        'shahtaj_assigned_booker_ids',
        'shahtaj_dm_job_ids',
    )
    def _compute_shahtaj_dm_dispatchable_orders(self):
        SaleOrder = self.env['sale.order'].sudo()
        base_domain = [
            ('state', 'in', ('sale', 'done')),
            ('shahtaj_delivery_status', 'in', ('pending', 'partial')),
            ('shahtaj_is_walk_in', '!=', True),
        ]
        for user in self:
            if not user.shahtaj_is_delivery_man:
                user.shahtaj_dm_dispatchable_order_ids = SaleOrder.browse()
                user.shahtaj_dm_dispatchable_order_count = 0
                continue
            domain = list(base_domain)
            if user.shahtaj_assigned_booker_ids:
                domain.append(
                    ('shahtaj_order_booker_id', 'in', user.shahtaj_assigned_booker_ids.ids),
                )
            orders = SaleOrder.search(domain, order='date_order desc', limit=80)
            user.shahtaj_dm_dispatchable_order_ids = orders
            user.shahtaj_dm_dispatchable_order_count = len(orders)

    @api.depends('shahtaj_is_delivery_man')
    def _compute_shahtaj_dm_walk_in_orders(self):
        SaleOrder = self.env['sale.order'].sudo()
        for user in self:
            if not user.shahtaj_is_delivery_man:
                user.shahtaj_dm_walk_in_order_ids = SaleOrder.browse()
                user.shahtaj_dm_walk_in_order_count = 0
                continue
            orders = SaleOrder.search([
                ('shahtaj_is_walk_in', '=', True),
                ('user_id', '=', user.id),
            ], order='date_order desc', limit=80)
            user.shahtaj_dm_walk_in_order_ids = orders
            user.shahtaj_dm_walk_in_order_count = len(orders)

    @api.depends('shahtaj_is_delivery_man')
    def _compute_shahtaj_dm_wallet_balance(self):
        Service = self.env['shahtaj.dm.recovery.service']
        for user in self:
            if not user.shahtaj_is_delivery_man:
                user.shahtaj_dm_wallet_balance = 0.0
                continue
            user.shahtaj_dm_wallet_balance = Service.wallet_balance(
                user, user.company_id or self.env.company,
            )

    @api.depends(
        'shahtaj_last_seen_at',
        'shahtaj_is_order_booker',
        'shahtaj_is_delivery_man',
    )
    def _compute_shahtaj_online_status(self):
        """Presence from Flutter heartbeat only (not Odoo Discuss im_status)."""
        now = fields.Datetime.now()
        online_after = now - timedelta(minutes=ONLINE_THRESHOLD_MINUTES)
        away_after = now - timedelta(minutes=AWAY_THRESHOLD_MINUTES)
        for user in self:
            if not user.shahtaj_is_order_booker and not user.shahtaj_is_delivery_man:
                user.shahtaj_online_status = False
                continue
            last_seen = user.shahtaj_last_seen_at
            if last_seen and last_seen >= online_after:
                user.shahtaj_online_status = 'online'
            elif last_seen and last_seen >= away_after:
                user.shahtaj_online_status = 'away'
            else:
                user.shahtaj_online_status = 'offline'

    def action_shahtaj_touch_presence(self):
        """Update last-seen timestamp so distributors see this field user as online.

        Called from the mobile heartbeat API, login, and /auth/me.
        Online window is ONLINE_THRESHOLD_MINUTES (default 5).
        """
        self.ensure_one()
        self.sudo().write({
            'shahtaj_last_seen_at': fields.Datetime.now(),
        })
        # Stored compute depends on last_seen; invalidate then read fresh status.
        self.invalidate_recordset(['shahtaj_online_status', 'shahtaj_last_seen_at'])
        last_seen = self.shahtaj_last_seen_at
        return {
            'online_status': self.shahtaj_online_status or 'offline',
            'last_seen_at': fields.Datetime.to_string(last_seen) if last_seen else False,
        }

    @api.model
    def _cron_refresh_order_booker_presence(self):
        """Light job: flip stale online/away field users when heartbeat expires.

        Only loads bookers and delivery men still marked online/away that are
        past their window (usually a few rows). Does not scan the full user table.
        """
        now = fields.Datetime.now()
        online_cut = now - timedelta(minutes=ONLINE_THRESHOLD_MINUTES)
        away_cut = now - timedelta(minutes=AWAY_THRESHOLD_MINUTES)
        candidates = self.sudo().search([
            '|',
            ('shahtaj_is_order_booker', '=', True),
            ('shahtaj_is_delivery_man', '=', True),
            '|',
            '&',
            ('shahtaj_online_status', '=', 'online'),
            '|',
            ('shahtaj_last_seen_at', '=', False),
            ('shahtaj_last_seen_at', '<', online_cut),
            '&',
            ('shahtaj_online_status', '=', 'away'),
            '|',
            ('shahtaj_last_seen_at', '=', False),
            ('shahtaj_last_seen_at', '<', away_cut),
        ], limit=200)
        if not candidates:
            return True
        candidates.invalidate_recordset(['shahtaj_online_status'])
        candidates._compute_shahtaj_online_status()
        candidates.flush_recordset(['shahtaj_online_status'])
        return True

    def _compute_task_subsets(self):
        """Split visit tasks into today / this week / older for hub views."""
        Task = self.env['shahtaj.visit.task']
        today = fields.Date.context_today(self)
        week_start, week_end = shahtaj_week_bounds(today)
        empty = Task.browse()
        for user in self:
            if user.shahtaj_is_order_booker:
                tasks = Task.search([
                    ('order_booker_id', '=', user.id),
                    ('task_kind', '=', 'order_booker'),
                    ('state', '!=', 'cancelled'),
                ], order='scheduled_date desc, route_id, shop_id')
            elif user.shahtaj_is_delivery_man:
                # DM progress uses delivery jobs; visit-task lists stay empty here.
                user.shahtaj_task_today_ids = empty
                user.shahtaj_task_week_ids = empty
                user.shahtaj_task_history_ids = empty
                continue
            else:
                user.shahtaj_task_today_ids = empty
                user.shahtaj_task_week_ids = empty
                user.shahtaj_task_history_ids = empty
                continue
            user.shahtaj_task_today_ids = tasks.filtered(
                lambda t: t.scheduled_date == today
            )
            user.shahtaj_task_week_ids = tasks.filtered(
                lambda t: week_start <= t.scheduled_date <= week_end
            )
            user.shahtaj_task_history_ids = tasks.filtered(
                lambda t: t.scheduled_date < week_start
            )

    def _compute_shahtaj_dm_delivery_today(self):
        """Today's assigned DM delivery jobs for daily progress hub."""
        DmDelivery = self.env['shahtaj.dm.delivery']
        today = fields.Date.context_today(self)
        empty = DmDelivery.browse()
        for user in self:
            if not user.shahtaj_is_delivery_man:
                user.shahtaj_dm_delivery_today_ids = empty
                continue
            user.shahtaj_dm_delivery_today_ids = DmDelivery.search([
                ('delivery_man_id', '=', user.id),
                ('scheduled_date', '=', today),
            ], order='partner_id, id')

    @api.depends(
        'shahtaj_is_order_booker',
        'shahtaj_is_delivery_man',
        'shahtaj_schedule_ids',
        'shahtaj_target_ids',
        'shahtaj_target_ids.progress_percent',
        'shahtaj_last_seen_at',
        'partner_id.im_status',
    )
    def _compute_shahtaj_stats(self):
        """Counts for distributor order booker / delivery man form and visit hub."""
        Task = self.env['shahtaj.visit.task']
        today = fields.Date.context_today(self)
        week_start, week_end = shahtaj_week_bounds(today)
        for user in self.filtered('shahtaj_is_order_booker'):
            user.shahtaj_schedule_count = len(user.shahtaj_schedule_ids.filtered('active'))
            active_targets = user.shahtaj_target_ids.filtered(
                lambda t: t.active
                and t.date_start <= today <= t.date_end
            )
            user.shahtaj_target_count = len(user.shahtaj_target_ids)
            if active_targets:
                best = active_targets.sorted('progress_percent', reverse=True)[0]
                user.shahtaj_active_target_progress = best.progress_percent
                if best.target_type == 'collective_weight':
                    uom = dict(
                        best._fields['target_weight_uom'].selection,
                    ).get(best.target_weight_uom, '')
                    user.shahtaj_active_target_summary = (
                        f'Weight: {best.achieved_value:.2f} / {best.target_value:.2f} {uom} '
                        f'({best.remaining_value:.2f} {uom} left)'
                    )
                elif best.target_type == 'product_bundle':
                    user.shahtaj_active_target_summary = (
                        f'Combined: {best.progress_percent:.0f}% complete'
                    )
                else:
                    user.shahtaj_active_target_summary = (
                        f'{best.target_type}: {best.achieved_value:.0f} / {best.target_value:.0f}'
                    )
            else:
                user.shahtaj_active_target_progress = 0.0
                user.shahtaj_active_target_summary = 'No active target'

            today_tasks = Task.search([
                ('order_booker_id', '=', user.id),
                ('task_kind', '=', 'order_booker'),
                ('scheduled_date', '=', today),
                ('state', '!=', 'cancelled'),
            ]).filtered(lambda t: t._shahtaj_belongs_on_booker_day_list())
            user.shahtaj_task_today_total = len(today_tasks)
            user.shahtaj_task_today_pending = len(
                today_tasks.filtered(lambda t: t.state in ('pending', 'in_progress'))
            )
            user.shahtaj_task_today_done = len(
                today_tasks.filtered(lambda t: t.state == 'completed')
            )
            user.shahtaj_task_today_progress = (
                user.shahtaj_task_today_done / user.shahtaj_task_today_total * 100.0
                if user.shahtaj_task_today_total else 0.0
            )

            week_tasks = Task.search([
                ('order_booker_id', '=', user.id),
                ('task_kind', '=', 'order_booker'),
                ('scheduled_date', '>=', week_start),
                ('scheduled_date', '<=', week_end),
                ('state', '!=', 'cancelled'),
            ])
            user.shahtaj_week_task_total = len(week_tasks)
            user.shahtaj_week_task_done = len(
                week_tasks.filtered(lambda t: t.state == 'completed')
            )
            user.shahtaj_week_task_progress = (
                user.shahtaj_week_task_done / user.shahtaj_week_task_total * 100.0
                if user.shahtaj_week_task_total else 0.0
            )
        # Delivery men: daily progress from today's assigned delivery jobs only
        # (not visit-task week %). Done = delivered or returned to WH.
        DmDelivery = self.env['shahtaj.dm.delivery']
        _dm_done = ('delivered', 'returned')
        for user in self.filtered(
            lambda u: u.shahtaj_is_delivery_man and not u.shahtaj_is_order_booker
        ):
            user.shahtaj_schedule_count = 0
            user.shahtaj_target_count = 0
            user.shahtaj_active_target_progress = 0.0
            user.shahtaj_active_target_summary = ''
            today_jobs = DmDelivery.search([
                ('delivery_man_id', '=', user.id),
                ('scheduled_date', '=', today),
            ])
            user.shahtaj_task_today_total = len(today_jobs)
            user.shahtaj_task_today_done = len(
                today_jobs.filtered(lambda j: j.state in _dm_done)
            )
            user.shahtaj_task_today_pending = len(
                today_jobs.filtered(lambda j: j.state not in _dm_done)
            )
            user.shahtaj_task_today_progress = (
                user.shahtaj_task_today_done / user.shahtaj_task_today_total * 100.0
                if user.shahtaj_task_today_total else 0.0
            )
            user.shahtaj_week_task_total = 0
            user.shahtaj_week_task_done = 0
            user.shahtaj_week_task_progress = 0.0
        for user in self.filtered(
            lambda u: not u.shahtaj_is_order_booker and not u.shahtaj_is_delivery_man
        ):
            user.shahtaj_schedule_count = 0
            user.shahtaj_target_count = 0
            user.shahtaj_task_today_total = 0
            user.shahtaj_task_today_pending = 0
            user.shahtaj_task_today_done = 0
            user.shahtaj_task_today_progress = 0.0
            user.shahtaj_week_task_total = 0
            user.shahtaj_week_task_done = 0
            user.shahtaj_week_task_progress = 0.0
            user.shahtaj_active_target_progress = 0.0
            user.shahtaj_active_target_summary = ''

    @api.model
    def _sync_shahtaj_distributor_booker_access(self):
        """Called from data on upgrade to refresh user access rules and flags."""
        from odoo.addons.shahtaj_oil.hooks import (
            _recompute_shahtaj_delivery_man_flags,
            _recompute_shahtaj_order_booker_flags,
            _sync_distributor_booker_user_rule,
            _sync_distributor_partner_rules,
        )
        _sync_distributor_partner_rules(self.env)
        _sync_distributor_booker_user_rule(self.env)
        _recompute_shahtaj_order_booker_flags(self.env)
        _recompute_shahtaj_delivery_man_flags(self.env)

    def _shahtaj_ensure_distributor_manage_booker(self):
        """Office roles (Dist/Manager) may activate/deactivate order booker logins."""
        if not self.env.user.has_group('shahtaj_oil.group_shahtaj_office_ops'):
            raise AccessError(_('Only distributors or managers can manage order booker accounts.'))
        booker_group = self.env.ref('shahtaj_oil.group_shahtaj_order_booker')
        for user in self.sudo().with_context(active_test=False):
            if booker_group not in user.group_ids:
                raise UserError(_(
                    'User "%(user)s" is not an order booker account.',
                    user=user.display_name,
                ))

    def action_shahtaj_deactivate_booker(self):
        self.ensure_one()
        self._shahtaj_ensure_distributor_manage_booker()
        self.sudo().write({'active': False})
        return {
            'type': 'ir.actions.act_window',
            'name': _('Order Bookers'),
            'res_model': 'res.users',
            'view_mode': 'list,form',
            'domain': [('shahtaj_is_order_booker', '=', True)],
            'context': {'search_default_active': 1},
            'target': 'current',
        }

    def action_shahtaj_activate_booker(self):
        self.ensure_one()
        self._shahtaj_ensure_distributor_manage_booker()
        self.sudo().write({'active': True})
        return {
            'type': 'ir.actions.act_window',
            'name': _('Order Bookers'),
            'res_model': 'res.users',
            'view_mode': 'list,form',
            'domain': [('shahtaj_is_order_booker', '=', True)],
            'context': {'search_default_active': 1},
            'target': 'current',
        }

    def _shahtaj_ensure_distributor_manage_delivery_man(self):
        if not self.env.user.has_group('shahtaj_oil.group_shahtaj_office_ops'):
            raise AccessError(_('Only distributors or managers can manage delivery man accounts.'))
        dm_group = self.env.ref('shahtaj_oil.group_shahtaj_delivery_man')
        for user in self.sudo().with_context(active_test=False):
            if dm_group not in user.group_ids:
                raise UserError(_(
                    'User "%(user)s" is not a delivery man account.',
                    user=user.display_name,
                ))

    def action_shahtaj_deactivate_delivery_man(self):
        self.ensure_one()
        self._shahtaj_ensure_distributor_manage_delivery_man()
        self.sudo().write({'active': False})
        return {
            'type': 'ir.actions.act_window',
            'name': _('Delivery Men'),
            'res_model': 'res.users',
            'view_mode': 'list,form',
            'domain': [('shahtaj_is_delivery_man', '=', True)],
            'context': {'search_default_active': 1, 'active_test': False},
            'target': 'current',
        }

    def action_shahtaj_activate_delivery_man(self):
        self.ensure_one()
        self._shahtaj_ensure_distributor_manage_delivery_man()
        self.sudo().write({'active': True})
        return {
            'type': 'ir.actions.act_window',
            'name': _('Delivery Men'),
            'res_model': 'res.users',
            'view_mode': 'list,form',
            'domain': [('shahtaj_is_delivery_man', '=', True)],
            'context': {'search_default_active': 1, 'active_test': False},
            'target': 'current',
        }

    def action_shahtaj_delete_delivery_man(self):
        self.ensure_one()
        self._shahtaj_ensure_distributor_manage_delivery_man()
        self.sudo().with_context(active_test=False).unlink()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Delivery Men'),
            'res_model': 'res.users',
            'view_mode': 'list,form',
            'domain': [('shahtaj_is_delivery_man', '=', True)],
            'context': {'search_default_active': 1, 'active_test': False},
            'target': 'current',
        }

    def _shahtaj_ensure_hq_manage_field_worker(self):
        """HQ / Settings may archive or restore Dist order bookers and delivery men."""
        user = self.env.user
        if not (
            user.has_group('base.group_system')
            or user.has_group('shahtaj_oil.group_shahtaj_manufacturer')
        ):
            raise AccessError(_(
                'Only Manufacturer or Administrators can manage field staff from HQ.'
            ))
        for worker in self.sudo().with_context(active_test=False):
            if not (worker.shahtaj_is_order_booker or worker.shahtaj_is_delivery_man):
                raise UserError(_(
                    'User "%(user)s" is not field staff.',
                    user=worker.display_name,
                ))
            if not worker.company_id.shahtaj_is_distributor_company:
                raise UserError(_(
                    'Field staff "%(user)s" is not attributed to a distributor.',
                    user=worker.display_name,
                ))

    def _shahtaj_hq_field_network_action(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _('Field Staff'),
            'res_model': 'res.users',
            'view_mode': 'list,form',
            'domain': [
                '|',
                ('shahtaj_is_order_booker', '=', True),
                ('shahtaj_is_delivery_man', '=', True),
                ('company_id.shahtaj_is_distributor_company', '=', True),
                ('active', '=', True),
            ],
            'context': {
                'search_default_group_company': 1,
                'shahtaj_hq_field_staff': True,
            },
            'target': 'current',
            'views': [
                (self.env.ref('shahtaj_oil.view_shahtaj_hq_field_network_list').id, 'list'),
                (self.env.ref('shahtaj_oil.view_shahtaj_hq_field_network_form').id, 'form'),
            ],
            'search_view_id': self.env.ref('shahtaj_oil.view_shahtaj_hq_field_network_search').id,
        }

    def _shahtaj_hq_archived_field_staff_action(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _('Archived Field Staff'),
            'res_model': 'res.users',
            'view_mode': 'list,form',
            'domain': [
                '|',
                ('shahtaj_is_order_booker', '=', True),
                ('shahtaj_is_delivery_man', '=', True),
                ('company_id.shahtaj_is_distributor_company', '=', True),
                ('active', '=', False),
            ],
            'context': {
                'search_default_group_company': 1,
                'active_test': False,
                'shahtaj_hq_field_staff': True,
            },
            'target': 'current',
            'views': [
                (self.env.ref('shahtaj_oil.view_shahtaj_hq_archived_field_staff_list').id, 'list'),
                (self.env.ref('shahtaj_oil.view_shahtaj_hq_field_network_form').id, 'form'),
            ],
            'search_view_id': self.env.ref('shahtaj_oil.view_shahtaj_hq_archived_field_staff_search').id,
        }

    def action_shahtaj_hq_archive_field_worker(self):
        self.ensure_one()
        self.shahtaj_hq_set_field_worker_active(self.id, False)
        return self._shahtaj_hq_field_network_action()

    def action_shahtaj_hq_restore_field_worker(self):
        self.ensure_one()
        self.shahtaj_hq_set_field_worker_active(self.id, True)
        return self._shahtaj_hq_archived_field_staff_action()

    @api.model
    def shahtaj_hq_set_field_worker_active(self, user_id, active):
        """Archive or restore one Dist field worker from HQ."""
        worker = self.sudo().with_context(active_test=False).browse(int(user_id)).exists()
        if not worker:
            raise UserError(_('Field staff member not found.'))
        worker._shahtaj_ensure_hq_manage_field_worker()
        worker.sudo().write({'active': bool(active)})
        return True

    def _shahtaj_hq_field_worker_ops_labels(self):
        """Return operational records that keep a worker on the current Dist."""
        self.ensure_one()
        worker = self.sudo().with_context(active_test=False)
        labels = []
        checks = [
            ('shahtaj.visit.task', ['|', ('order_booker_id', '=', worker.id), ('delivery_man_id', '=', worker.id)], 'visit tasks'),
            ('shahtaj.visit', [('order_booker_id', '=', worker.id)], 'shop visits'),
            ('shahtaj.weekly.schedule', [('order_booker_id', '=', worker.id)], 'weekly schedules'),
            ('shahtaj.visit.target', [('order_booker_id', '=', worker.id)], 'sales targets'),
            ('sale.order', [('shahtaj_order_booker_id', '=', worker.id)], 'shop orders'),
            ('shahtaj.dm.delivery', [('delivery_man_id', '=', worker.id)], 'delivery jobs'),
        ]
        for model, domain, label in checks:
            if model not in self.env:
                continue
            if self.env[model].sudo().with_context(active_test=False).search_count(domain):
                labels.append(label)
        if worker.shahtaj_is_delivery_man:
            van = worker._shahtaj_get_van_location()
            if van and self.env['stock.quant'].sudo().search_count([
                ('location_id', '=', van.id),
                ('quantity', '>', 0),
            ]):
                labels.append('van stock')
        return labels

    @api.model
    def shahtaj_hq_update_field_worker(self, user_id, vals):
        """Edit one Dist field worker from HQ: identity, password, or Dist attribution."""
        self.env['res.company']._shahtaj_assert_manufacturer_portal()
        vals = vals or {}
        worker = self.sudo().with_context(active_test=False).browse(int(user_id)).exists()
        if not worker:
            raise UserError(_('Field staff member not found.'))
        worker._shahtaj_ensure_hq_manage_field_worker()

        name = (vals.get('name') if 'name' in vals else worker.name) or ''
        name = name.strip()
        login = self._shahtaj_normalize_login(
            vals.get('login') if 'login' in vals else worker.login
        )
        employee_code = (
            vals.get('employee_code')
            if 'employee_code' in vals or 'shahtaj_employee_code' in vals
            else worker.shahtaj_employee_code
        )
        employee_code = (employee_code or '').strip()
        password = vals.get('password') or ''
        try:
            distributor_id = int(vals.get('distributor_id') or worker.company_id.id or 0)
        except (TypeError, ValueError):
            distributor_id = 0

        if not name:
            raise UserError(_('Full name is required.'))
        if not login:
            raise UserError(_('Login is required.'))
        if self._shahtaj_login_conflict(login, exclude_ids=worker.ids):
            raise UserError(_('Login "%s" is already used.', login))

        company = worker.company_id
        if distributor_id and distributor_id != worker.company_id.id:
            company = self.env['res.company'].sudo().with_context(active_test=False).browse(
                distributor_id
            ).exists()
            if not company or not company.shahtaj_is_distributor_company:
                raise UserError(_('Choose a valid distributor company.'))
            if not company.active:
                raise UserError(_('Cannot move field staff to an archived distributor.'))
            ops_labels = worker._shahtaj_hq_field_worker_ops_labels()
            if ops_labels:
                raise UserError(_(
                    'Cannot move %(user)s to another distributor because this field staff member already has %(ops)s.',
                    user=worker.display_name,
                    ops=', '.join(ops_labels),
                ))

        write_vals = {
            'name': name,
            'login': login,
            'shahtaj_employee_code': employee_code or False,
        }
        if password:
            write_vals['password'] = password
        if company and company.id != worker.company_id.id:
            write_vals['company_id'] = company.id
            write_vals['company_ids'] = [(6, 0, [company.id])]
        worker.sudo().write(write_vals)
        worker._shahtaj_stamp_distributor_partner_company()
        if worker.shahtaj_is_delivery_man:
            worker._shahtaj_ensure_new_dm_van_locations()
        self.env['shahtaj.activity.log'].log_business(
            operation='hq.field_worker.update',
            name='Field staff updated',
            related_record=worker,
            message=_(
                'Updated %(login)s for %(distributor)s',
                login=worker.login,
                distributor=worker.company_id.name,
            ),
        )
        return {
            'id': worker.id,
            'name': worker.name,
            'login': worker.login,
            'company_id': worker.company_id.id,
            'employee_code': worker.shahtaj_employee_code or '',
        }

    def action_shahtaj_hq_edit_field_worker(self):
        self.ensure_one()
        self._shahtaj_ensure_hq_manage_field_worker()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Edit Field Staff'),
            'res_model': 'shahtaj.hq.edit.field.worker.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_worker_id': self.id,
                'shahtaj_hq_field_staff': True,
            },
        }

    def action_shahtaj_dm_view_jobs(self):
        """Open this delivery man's jobs (distributor dispatch view)."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Delivery Jobs — %s', self.name),
            'res_model': 'shahtaj.dm.delivery',
            'view_mode': 'list,form',
            'domain': [('delivery_man_id', '=', self.id)],
            'context': {'default_delivery_man_id': self.id},
            'target': 'current',
        }

    def action_shahtaj_dm_view_open_jobs(self):
        self.ensure_one()
        action = self.action_shahtaj_dm_view_jobs()
        action['domain'] = [
            ('delivery_man_id', '=', self.id),
            ('state', 'in', ('not_ready', 'ready', 'picked', 'partial')),
        ]
        action['name'] = _('Open Jobs — %s', self.name)
        return action

    def action_shahtaj_dm_view_jobs_today(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        action = self.action_shahtaj_dm_view_jobs()
        action['domain'] = [
            ('delivery_man_id', '=', self.id),
            ('scheduled_date', '=', today),
        ]
        action['name'] = _('Today\'s Jobs — %s', self.name)
        return action

    def action_shahtaj_open_van_stock(self):
        """Open free WH ↔ van transfer screen for this delivery man."""
        self.ensure_one()
        user = self.env.user
        if user.shahtaj_is_delivery_man and user.id == self.id:
            return self.env['shahtaj.dm.van.transfer'].action_open()
        if not user._shahtaj_can_manage_dm_stock():
            raise UserError(_(
                'Only distributors, managers, or warehouse incharge can manage '
                'another delivery man\'s van.'
            ))
        return self.env['shahtaj.dm.van.transfer'].with_context(
            shahtaj_delivery_man_id=self.id,
        ).action_open()

    def action_shahtaj_open_today_load(self):
        """Open Today Load dashboard for this delivery man (distributor or DM self)."""
        self.ensure_one()
        user = self.env.user
        if user.shahtaj_is_delivery_man and user.id == self.id:
            return self.env['shahtaj.dm.today.load'].action_open()
        if not user._shahtaj_can_manage_dm_stock():
            raise UserError(_(
                'Only distributors, managers, or warehouse incharge can open '
                'another delivery man\'s load board.'
            ))
        return self.env['shahtaj.dm.today.load'].with_context(
            shahtaj_delivery_man_id=self.id,
        ).action_open()

    def action_shahtaj_dm_collect_payment(self):
        """Open collect-payment wizard for this DM (optional shop later)."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Collect Payment — %s', self.display_name),
            'res_model': 'shahtaj.dm.collect.payment',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_delivery_man_id': self.id,
                'lock_delivery_man': True,
            },
        }

    def action_shahtaj_dm_walk_in(self):
        """Open walk-in delivery wizard for this DM's van."""
        self.ensure_one()
        return self.env['shahtaj.dm.walk.in'].with_context(
            shahtaj_delivery_man_id=self.id,
            default_delivery_man_id=self.id,
            lock_delivery_man=True,
        ).action_open()

    def action_shahtaj_dm_view_walk_in_orders(self):
        """Open this DM's walk-in sale orders (tagged in shared SO list)."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Walk-in Orders — %s', self.display_name),
            'res_model': 'sale.order',
            'view_mode': 'list,form',
            'domain': [
                ('shahtaj_is_walk_in', '=', True),
                ('user_id', '=', self.id),
            ],
            'context': {
                'create': False,
                'search_default_walk_in': 1,
            },
        }

    def action_shahtaj_dm_settle_wallet(self):
        """Distributor: settle this DM's wallet cash to bank."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Settle Wallet — %s', self.display_name),
            'res_model': 'shahtaj.dm.wallet.settle',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_delivery_man_id': self.id,
            },
        }

    def action_shahtaj_dm_view_wallet_collections(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Wallet Collections — %s', self.display_name),
            'res_model': 'account.payment',
            'view_mode': 'list,form',
            'views': [
                (self.env.ref('shahtaj_oil.view_shahtaj_dm_wallet_collection_list').id, 'list'),
                (self.env.ref('shahtaj_oil.view_shahtaj_dm_wallet_collection_form').id, 'form'),
            ],
            'domain': [
                ('shahtaj_is_dm_wallet_collection', '=', True),
                ('shahtaj_collected_by_dm_id', '=', self.id),
            ],
            'context': {'create': False, 'edit': False, 'delete': False},
        }

    def action_shahtaj_open_van_inventory_quants(self):
        """Open raw stock.quant list for this DM van (read-only inspect)."""
        self.ensure_one()
        van = self._shahtaj_get_van_location()
        if not van:
            # Ensure van exists so distributor can start loading before first job
            van = self.env['shahtaj.dm.delivery']._ensure_van_location_for_dm(self)
        return self.env['shahtaj.dm.delivery']._action_open_van_quants(
            van,
            title=_('Van Inventory — %(dm)s', dm=self.display_name),
        )

    def action_shahtaj_open_dispatch_orders(self):
        """Open confirmed orders still to deliver (optionally filtered by assigned bookers)."""
        self.ensure_one()
        domain = [
            ('state', 'in', ('sale', 'done')),
            ('shahtaj_delivery_status', 'in', ('pending', 'partial')),
        ]
        if self.shahtaj_assigned_booker_ids:
            domain.append(
                ('shahtaj_order_booker_id', 'in', self.shahtaj_assigned_booker_ids.ids),
            )
        return {
            'type': 'ir.actions.act_window',
            'name': _('Dispatch Orders — %s', self.name),
            'res_model': 'sale.order',
            'view_mode': 'list,form',
            'domain': domain,
            'context': {
                'create': False,
                'shahtaj_default_delivery_man_id': self.id,
            },
            'target': 'current',
        }

    def action_shahtaj_dm_view_pending_orders(self):
        """Compatibility alias → delivery jobs list."""
        return self.action_shahtaj_dm_view_jobs()

    def action_shahtaj_view_tasks_today(self):
        self.ensure_one()
        Task = self.env['shahtaj.visit.task']
        Task.sudo()._auto_generate_window(order_booker=self)
        today = fields.Date.context_today(self)
        return {
            'type': 'ir.actions.act_window',
            'name': 'Tasks Today',
            'res_model': 'shahtaj.visit.task',
            'view_mode': 'list,form',
            'domain': [
                ('order_booker_id', '=', self.id),
                ('scheduled_date', '=', today),
                ('state', 'not in', ['cancelled']),
            ],
        }

    def action_shahtaj_view_schedules(self):
        return self.action_shahtaj_manage_schedules()

    def action_shahtaj_manage_schedules(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Weekly Routes — %s', self.name),
            'res_model': 'shahtaj.weekly.schedule',
            'view_mode': 'list,form',
            'domain': [('order_booker_id', '=', self.id)],
            'context': {
                'default_order_booker_id': self.id,
                'shahtaj_schedule_planner': True,
            },
            'views': [
                (
                    self.env.ref(
                        'shahtaj_oil.view_shahtaj_weekly_schedule_list_planner'
                    ).id,
                    'list',
                ),
                (
                    self.env.ref(
                        'shahtaj_oil.view_shahtaj_weekly_schedule_form_planner'
                    ).id,
                    'form',
                ),
            ],
            'target': 'current',
        }

    def action_shahtaj_view_targets(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Targets',
            'res_model': 'shahtaj.visit.target',
            'view_mode': 'list,form',
            'domain': [('order_booker_id', '=', self.id)],
        }

    def action_shahtaj_open_schedule_hub(self):
        return self.action_shahtaj_manage_schedules()

    def action_shahtaj_open_visit_hub(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Visit Tasks',
            'res_model': 'res.users',
            'view_mode': 'form',
            'res_id': self.id,
            'views': [
                (self.env.ref('shahtaj_oil.view_shahtaj_visit_hub_form').id, 'form'),
            ],
            'target': 'current',
        }

    def action_shahtaj_open_day_progress(self):
        """Open day-wise visit progress with date / month filters."""
        self.ensure_one()
        return self.env['shahtaj.visit.day.progress'].action_open_for_user(self)
