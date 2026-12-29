# -*- coding: utf-8 -*-
"""Link confirmed sales orders back to the shop visit and daily task."""
from datetime import datetime, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_compare


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    shahtaj_visit_id = fields.Many2one(
        'shahtaj.visit',
        string='Shop Visit',
        ondelete='set null',
        copy=False,
        index=True,
    )
    shahtaj_visit_task_id = fields.Many2one(
        'shahtaj.visit.task',
        string='Visit Task',
        ondelete='set null',
        copy=False,
        index=True,
    )
    shahtaj_order_booker_id = fields.Many2one(
        'res.users',
        string='Order Booker',
        index=True,
        copy=False,
        domain="[('shahtaj_is_order_booker', '=', True), ('active', '=', True)]",
        help='Salesperson credited for booker targets and performance. '
             'Set from the shop visit for field orders, or chosen on '
             'distributor portal / native create when entering on behalf of a booker.',
    )
    shahtaj_attribution = fields.Selection(
        [
            ('order_booker', 'Order Booker'),
            ('distributor', 'Distributor-generated'),
        ],
        string='Sales Attribution',
        index=True,
        copy=False,
        help='Who the sale is credited to. Field visit orders are always '
             'Order Booker. Direct distributor entry must choose booker or '
             'Distributor-generated.',
    )
    shahtaj_shop_id = fields.Many2one(
        'res.partner',
        string='Shop',
        related='partner_id',
        store=True,
        readonly=True,
    )
    shahtaj_is_walk_in = fields.Boolean(
        string='Walk-in',
        related='partner_id.shahtaj_is_walk_in',
        store=True,
        index=True,
        readonly=True,
        help='Cash-and-carry van sale to a non-shop walk-in customer.',
    )
    shahtaj_delivery_man_id = fields.Many2one(
        'res.users',
        string='Delivery Man (booker link)',
        compute='_compute_shahtaj_delivery_man_id',
        store=True,
        index=True,
        help='Suggested DM from order booker assignment (auto). '
             'Manual dispatch uses the delivery job instead.',
    )
    shahtaj_dm_delivery_ids = fields.One2many(
        'shahtaj.dm.delivery',
        'sale_order_id',
        string='DM Delivery Jobs',
    )
    shahtaj_dm_delivery_count = fields.Integer(
        string='DM Jobs',
        compute='_compute_shahtaj_dm_delivery_count',
    )
    shahtaj_assigned_dm_id = fields.Many2one(
        'res.users',
        string='Assigned Delivery Man',
        compute='_compute_shahtaj_assigned_dm_id',
        help='Delivery man on the active DM job for this sales order.',
    )
    shahtaj_dm_scheduled_date = fields.Date(
        string='DM Delivery Day',
        compute='_compute_shahtaj_assigned_dm_id',
    )
    shahtaj_planned_delivery_date = fields.Date(
        string='Planned Delivery Date',
        compute='_compute_shahtaj_planned_delivery_date',
        inverse='_inverse_shahtaj_planned_delivery_date',
        help=(
            'Updates open DM jobs (including returned jobs being rescheduled). '
            'Locked only while stock is on the van for today’s open trip, or when '
            'every job is fully delivered. Unlocked after return, DM End Day, or '
            'when the calendar day has passed.'
        ),
    )
    shahtaj_can_edit_delivery_plan = fields.Boolean(
        compute='_compute_shahtaj_can_edit_delivery_plan',
    )

    shahtaj_delivery_status = fields.Selection(
        [
            ('no_stock', 'No Stock Moves'),
            ('pending', 'To Deliver'),
            ('partial', 'Partially Delivered'),
            ('done', 'Fully Delivered'),
        ],
        string='Delivery Status',
        compute='_compute_shahtaj_delivery_status',
        store=True,
    )
    shahtaj_qty_to_deliver = fields.Float(
        string='Qty Still to Deliver',
        compute='_compute_shahtaj_delivery_status',
        digits='Product Unit of Measure',
        store=True,
    )
    shahtaj_approval_state = fields.Selection(
        [
            ('none', 'Standard'),
            ('to_approve', 'Verification Required'),
            ('approved', 'Verified'),
            ('rejected', 'Rejected'),
        ],
        string='Verification Status',
        default='none',
        index=True,
        tracking=True,
        copy=False,
    )
    shahtaj_approval_reason_discount = fields.Boolean(
        string='Needs Discount Approval',
        default=False,
        copy=False,
        index=True,
    )
    shahtaj_approval_reason_credit = fields.Boolean(
        string='Needs Credit Approval',
        default=False,
        copy=False,
        index=True,
    )
    shahtaj_approval_reasons_display = fields.Char(
        string='Verification Reasons',
        compute='_compute_shahtaj_approval_reasons_display',
        store=True,
    )
    shahtaj_has_discount = fields.Boolean(
        string='Has Discount',
        compute='_compute_shahtaj_discount_summary',
        store=True,
        index=True,
    )
    shahtaj_catalog_amount_total = fields.Monetary(
        string='Catalog Total',
        compute='_compute_shahtaj_discount_summary',
        currency_field='currency_id',
        store=True,
    )
    shahtaj_total_discount_amount = fields.Monetary(
        string='Total Discount Amount',
        compute='_compute_shahtaj_discount_summary',
        currency_field='currency_id',
        store=True,
    )
    shahtaj_discount_reasons = fields.Char(
        string='Discount Reasons',
        compute='_compute_shahtaj_discount_summary',
        store=True,
    )
    shahtaj_verified_by_id = fields.Many2one(
        'res.users',
        string='Verified By',
        readonly=True,
        copy=False,
    )
    shahtaj_verified_at = fields.Datetime(
        string='Verified At',
        readonly=True,
        copy=False,
    )
    shahtaj_rejection_reason = fields.Text(
        string='Rejection Reason',
        copy=False,
    )
    shahtaj_shop_category = fields.Selection(
        related='partner_id.shahtaj_shop_category',
        string='Shop Category',
        readonly=True,
    )
    shahtaj_shop_credit_limit = fields.Float(
        related='partner_id.credit_limit',
        string='Shop Credit Limit',
        readonly=True,
    )
    shahtaj_shop_outstanding = fields.Monetary(
        related='partner_id.outstanding_balance',
        string='Shop Posted Outstanding',
        currency_field='currency_id',
        readonly=True,
    )
    shahtaj_shop_pending_exposure = fields.Monetary(
        string='Shop Pending Orders',
        compute='_compute_shahtaj_shop_credit_snapshot',
        currency_field='currency_id',
    )
    shahtaj_shop_uninvoiced_exposure = fields.Monetary(
        string='Shop Confirmed (Not Invoiced)',
        compute='_compute_shahtaj_shop_credit_snapshot',
        currency_field='currency_id',
    )
    shahtaj_shop_effective_outstanding = fields.Monetary(
        string='Shop Effective Outstanding',
        compute='_compute_shahtaj_shop_credit_snapshot',
        currency_field='currency_id',
    )
    shahtaj_shop_credit_would_exceed = fields.Boolean(
        string='Credit Limit Exceeded',
        compute='_compute_shahtaj_shop_credit_snapshot',
    )
    shahtaj_shop_credit_shortfall = fields.Monetary(
        string='Over Credit Limit By',
        compute='_compute_shahtaj_shop_credit_snapshot',
        currency_field='currency_id',
    )
    shahtaj_shop_credit_remaining = fields.Monetary(
        string='Shop Credit Remaining',
        compute='_compute_shahtaj_shop_credit_snapshot',
        currency_field='currency_id',
    )
    shahtaj_shop_lifetime_sales = fields.Monetary(
        string='Shop Lifetime Sales',
        compute='_compute_shahtaj_shop_history',
        currency_field='currency_id',
    )
    shahtaj_shop_confirmed_order_count = fields.Integer(
        string='Shop Confirmed Orders',
        compute='_compute_shahtaj_shop_history',
    )
    shahtaj_shop_past_discount_total = fields.Monetary(
        string='Past Discounts Total',
        compute='_compute_shahtaj_shop_history',
        currency_field='currency_id',
    )
    shahtaj_shop_past_discount_count = fields.Integer(
        string='Past Discounted Orders',
        compute='_compute_shahtaj_shop_history',
    )
    shahtaj_shop_last_discount_date = fields.Datetime(
        string='Last Discount Date',
        compute='_compute_shahtaj_shop_history',
    )
    shahtaj_shop_last_discount_amount = fields.Monetary(
        string='Last Discount Amount',
        compute='_compute_shahtaj_shop_history',
        currency_field='currency_id',
    )

    @api.depends(
        'partner_id',
        'partner_id.credit_limit',
        'partner_id.outstanding_balance',
        'partner_id.shahtaj_shop_category',
        'partner_id.use_partner_credit_limit',
        'amount_total',
        'state',
        'invoice_status',
    )
    def _compute_shahtaj_shop_credit_snapshot(self):
        for order in self:
            partner = order.partner_id
            if not partner or not partner.is_shahtaj_shop:
                order.shahtaj_shop_pending_exposure = 0.0
                order.shahtaj_shop_uninvoiced_exposure = 0.0
                order.shahtaj_shop_effective_outstanding = 0.0
                order.shahtaj_shop_credit_remaining = 0.0
                order.shahtaj_shop_credit_would_exceed = False
                order.shahtaj_shop_credit_shortfall = 0.0
                continue
            snap = partner._shahtaj_get_credit_snapshot()
            order.shahtaj_shop_pending_exposure = snap['pending_order_exposure']
            order.shahtaj_shop_uninvoiced_exposure = snap['confirmed_uninvoiced_exposure']
            order.shahtaj_shop_effective_outstanding = snap['effective_outstanding']
            order.shahtaj_shop_credit_remaining = snap['credit_remaining']
            order.shahtaj_shop_credit_would_exceed = snap['would_exceed']
            order.shahtaj_shop_credit_shortfall = snap['shortfall']

    @api.depends('partner_id')
    def _compute_shahtaj_shop_history(self):
        orders = self.filtered('partner_id')
        stats_map = self._shahtaj_batch_shop_stats(
            orders.partner_id.ids,
            exclude_order_ids=orders.ids,
        )
        empty = {
            'lifetime_sales': 0.0,
            'confirmed_order_count': 0,
            'past_discount_total': 0.0,
            'past_discount_count': 0,
            'last_discount_date': False,
            'last_discount_amount': 0.0,
        }
        for order in self:
            stats = stats_map.get(order.partner_id.id, empty) if order.partner_id else empty
            order.shahtaj_shop_lifetime_sales = stats['lifetime_sales']
            order.shahtaj_shop_confirmed_order_count = stats['confirmed_order_count']
            order.shahtaj_shop_past_discount_total = stats['past_discount_total']
            order.shahtaj_shop_past_discount_count = stats['past_discount_count']
            order.shahtaj_shop_last_discount_date = stats['last_discount_date']
            order.shahtaj_shop_last_discount_amount = stats['last_discount_amount']

    @api.model
    def _shahtaj_batch_shop_stats(self, partner_ids, exclude_order_ids=None):
        """Aggregate shop sales/discount history for distributor decision screens."""
        if not partner_ids:
            return {}
        exclude_ids = set(exclude_order_ids or [])
        SaleOrder = self.sudo()
        confirmed_domain = [
            ('partner_id', 'in', partner_ids),
            ('state', 'in', ('sale', 'done')),
        ]
        if exclude_ids:
            confirmed_domain.append(('id', 'not in', list(exclude_ids)))

        default = {
            'lifetime_sales': 0.0,
            'confirmed_order_count': 0,
            'past_discount_total': 0.0,
            'past_discount_count': 0,
            'last_discount_date': False,
            'last_discount_amount': 0.0,
        }
        stats = {pid: dict(default) for pid in partner_ids}

        for row in SaleOrder.read_group(
            confirmed_domain,
            ['amount_total:sum'],
            ['partner_id'],
        ):
            partner = row.get('partner_id')
            if not partner:
                continue
            stats[partner[0]]['lifetime_sales'] = row.get('amount_total') or 0.0

        for row in SaleOrder.read_group(
            confirmed_domain,
            ['partner_id'],
            ['partner_id'],
        ):
            partner = row.get('partner_id')
            if not partner:
                continue
            stats[partner[0]]['confirmed_order_count'] = row.get('partner_id_count') or row.get('__count') or 0

        discount_domain = confirmed_domain + [('shahtaj_has_discount', '=', True)]
        for row in SaleOrder.read_group(
            discount_domain,
            ['shahtaj_total_discount_amount:sum'],
            ['partner_id'],
        ):
            partner = row.get('partner_id')
            if not partner:
                continue
            stats[partner[0]]['past_discount_total'] = row.get('shahtaj_total_discount_amount') or 0.0

        for row in SaleOrder.read_group(
            discount_domain,
            ['partner_id'],
            ['partner_id'],
        ):
            partner = row.get('partner_id')
            if not partner:
                continue
            stats[partner[0]]['past_discount_count'] = row.get('partner_id_count') or row.get('__count') or 0

        for order in SaleOrder.search(
            discount_domain,
            order='date_order desc, id desc',
        ):
            pid = order.partner_id.id
            if pid not in stats or stats[pid]['last_discount_date']:
                continue
            stats[pid]['last_discount_date'] = order.date_order
            stats[pid]['last_discount_amount'] = order.shahtaj_total_discount_amount or 0.0
            if all(
                stats[p]['last_discount_date'] or not stats[p]['past_discount_count']
                for p in partner_ids
            ):
                break

        return stats

    def action_shahtaj_open_shop(self):
        """Open native shop form for credit/account review."""
        self.ensure_one()
        if not self.partner_id:
            return False
        return {
            'type': 'ir.actions.act_window',
            'name': _('Shop — %s', self.partner_id.name),
            'res_model': 'res.partner',
            'res_id': self.partner_id.id,
            'view_mode': 'form',
            'target': 'current',
            'views': [
                (self.env.ref('shahtaj_oil.view_shahtaj_shop_form').id, 'form'),
            ],
        }

    def action_shahtaj_view_shop_orders(self):
        """Open confirmed sales history for this shop."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Shop Orders — %s', self.partner_id.display_name),
            'res_model': 'sale.order',
            'view_mode': 'list,form',
            'domain': [
                ('partner_id', '=', self.partner_id.id),
                ('state', 'in', ('sale', 'done')),
            ],
            'context': {'create': False},
        }

    def action_shahtaj_view_shop_discounted_orders(self):
        """Open past discounted orders for this shop."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Past Discounts — %s', self.partner_id.display_name),
            'res_model': 'sale.order',
            'view_mode': 'list,form',
            'domain': [
                ('partner_id', '=', self.partner_id.id),
                ('state', 'in', ('sale', 'done')),
                ('shahtaj_has_discount', '=', True),
            ],
            'context': {'create': False},
        }

    @api.depends('shahtaj_approval_reason_discount', 'shahtaj_approval_reason_credit')
    def _compute_shahtaj_approval_reasons_display(self):
        reason_labels = {
            'discount': _('Discount'),
            'credit': _('Credit Limit'),
        }
        for order in self:
            parts = [
                reason_labels[key]
                for key, enabled in (
                    ('discount', order.shahtaj_approval_reason_discount),
                    ('credit', order.shahtaj_approval_reason_credit),
                )
                if enabled
            ]
            order.shahtaj_approval_reasons_display = ', '.join(parts) if parts else False

    @api.model
    def _shahtaj_evaluate_field_order_approval(
        self,
        partner,
        order_amount,
        has_discount,
        exclude_order_ids=None,
    ):
        """Return approval flags for a field order (visit) before or after SO create."""
        needs_discount = bool(has_discount)
        needs_credit = False
        if partner and partner._shahtaj_credit_enforcement_applies():
            snap = partner._shahtaj_get_credit_snapshot(
                exclude_order_ids=exclude_order_ids,
                extra_order_amount=order_amount or 0.0,
            )
            needs_credit = snap['would_exceed']
        needs_approval = needs_discount or needs_credit
        reasons = []
        if needs_discount:
            reasons.append('discount')
        if needs_credit:
            reasons.append('credit')
        return {
            'needs_discount': needs_discount,
            'needs_credit': needs_credit,
            'needs_approval': needs_approval,
            'approval_state': 'to_approve' if needs_approval else 'none',
            'approval_reasons': reasons,
        }

    def _shahtaj_get_approval_reasons_list(self):
        self.ensure_one()
        reasons = []
        if self.shahtaj_approval_reason_discount:
            reasons.append('discount')
        if self.shahtaj_approval_reason_credit:
            reasons.append('credit')
        return reasons

    def _shahtaj_field_order_approval_vals(self):
        """Recompute verification flags for a draft field sales order."""
        self.ensure_one()
        lines = self.order_line.filtered(
            lambda l: not l.display_type and l.product_id
        )
        order_amount = self.amount_total or 0.0
        if lines:
            line_total = sum(lines.mapped('price_subtotal'))
            if line_total:
                order_amount = line_total
        has_discount = any(lines.mapped('shahtaj_has_discount'))
        req = self._shahtaj_evaluate_field_order_approval(
            self.partner_id,
            order_amount,
            has_discount,
            exclude_order_ids=self.ids,
        )
        return {
            'shahtaj_approval_reason_discount': req['needs_discount'],
            'shahtaj_approval_reason_credit': req['needs_credit'],
            'shahtaj_approval_state': req['approval_state'],
        }

    @api.depends(
        'order_line.shahtaj_total_discount',
        'order_line.shahtaj_has_discount',
        'order_line.shahtaj_catalog_price',
        'order_line.product_uom_qty',
        'order_line.shahtaj_discount_reason',
        'order_line.price_unit',
    )
    def _compute_shahtaj_discount_summary(self):
        for order in self:
            lines = order.order_line.filtered(lambda l: not l.display_type and l.product_id)
            has_disc = any(l.shahtaj_has_discount for l in lines)
            order.shahtaj_has_discount = has_disc
            order.shahtaj_total_discount_amount = sum(lines.mapped('shahtaj_total_discount'))
            order.shahtaj_catalog_amount_total = sum((l.shahtaj_catalog_price or l.price_unit) * l.product_uom_qty for l in lines)
            reasons = [l.shahtaj_discount_reason for l in lines if l.shahtaj_discount_reason]
            # Unique non-empty reasons preserved in order
            seen = set()
            unique_reasons = [r for r in reasons if not (r in seen or seen.add(r))]
            order.shahtaj_discount_reasons = ', '.join(unique_reasons) if unique_reasons else False

    def _shahtaj_user_is_distributor(self):
        user = self.env.user
        return user.has_group('shahtaj_oil.group_shahtaj_office_ops') or user.has_group(
            'shahtaj_oil.group_shahtaj_distributor_financial'
        )

    def _shahtaj_user_can_approve_orders(self):
        """Distributor and Manager (via order_approver technical group)."""
        return self.env.user.has_group('shahtaj_oil.group_shahtaj_order_approver')

    def _shahtaj_assert_order_approver(self):
        """KPO and other Dist staff stay view-only on verification approve / reject."""
        if self.env.su:
            return
        if not self._shahtaj_user_can_approve_orders():
            raise UserError(_(
                'Only a distributor or manager can approve or reject verification orders.'
            ))

    def _shahtaj_assert_verification_line_edit(self):
        """Only Dist/Manager may change lines while a quotation waits for verification."""
        if self.env.su:
            return
        for order in self:
            if (
                order.shahtaj_approval_state == 'to_approve'
                and order.state in ('draft', 'sent')
                and not order._shahtaj_user_can_approve_orders()
            ):
                raise UserError(_(
                    'Only a distributor or manager can edit %(order)s while it is waiting for verification.',
                    order=order.display_name,
                ))

    def _shahtaj_action_open_credit_override_wizard(self, action_type):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Credit Limit Exceeded — %s', self.partner_id.display_name),
            'res_model': 'shahtaj.credit.override.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_sale_order_id': self.id,
                'default_action_type': action_type,
            },
        }

    def _shahtaj_do_approve_order(self):
        """Approve and confirm a discounted order (credit check must be done by caller)."""
        for order in self:
            if order.state not in ('draft', 'sent'):
                continue
            order.write({
                'shahtaj_approval_state': 'approved',
                'shahtaj_verified_by_id': self.env.user.id,
                'shahtaj_verified_at': fields.Datetime.now(),
            })
            order.with_context(shahtaj_skip_credit_check=True).action_confirm()
            order._shahtaj_recompute_visit_targets()
            self.env['shahtaj.activity.log'].log_business(
                operation='order.approved',
                name='Approve discounted order',
                related_record=order,
                message=_(
                    'Distributor %(user)s approved order %(order)s (Reasons: %(reasons)s, Discount: %(disc)s)',
                    user=self.env.user.name,
                    order=order.name,
                    reasons=order.shahtaj_approval_reasons_display or _('Standard'),
                    disc=order.shahtaj_total_discount_amount,
                ),
            )
        return True

    def action_shahtaj_approve_order(self):
        """Distributor approves a discounted order; credit warning if over limit."""
        self._shahtaj_assert_order_approver()
        for order in self:
            if order.state not in ('draft', 'sent'):
                continue
            if not self.env.context.get('shahtaj_skip_credit_check'):
                partner = order.partner_id
                if partner._shahtaj_credit_enforcement_applies():
                    snap = partner._shahtaj_get_credit_snapshot()
                    if snap['would_exceed']:
                        return order._shahtaj_action_open_credit_override_wizard('approve')
            order._shahtaj_do_approve_order()
        return True

    def action_shahtaj_reject_order(self, reason=None):
        """Distributor rejects a discounted or field order."""
        self._shahtaj_assert_order_approver()
        for order in self:
            order.write({
                'shahtaj_approval_state': 'rejected',
                'shahtaj_verified_by_id': self.env.user.id,
                'shahtaj_verified_at': fields.Datetime.now(),
                'shahtaj_rejection_reason': reason or order.shahtaj_rejection_reason or _('Rejected by distributor'),
            })
            if order.state not in ('cancel',):
                order._action_cancel()
            self.env['shahtaj.activity.log'].log_business(
                operation='order.rejected',
                name='Reject order',
                related_record=order,
                message=_(
                    'Distributor %(user)s rejected order %(order)s. Reason: %(reason)s',
                    user=self.env.user.name,
                    order=order.name,
                    reason=order.shahtaj_rejection_reason,
                ),
            )
        return True

    def _shahtaj_assert_not_cancelled(self):
        """Cancelled orders cannot be invoiced or delivered."""
        for order in self:
            if order.state == 'cancel':
                raise UserError(_(
                    'Cancelled order "%(order)s" cannot be invoiced or delivered.',
                    order=order.display_name,
                ))

    def action_shahtaj_cancel_order(self):
        """Distributor cancels a live order that is not invoiced or delivered."""
        for order in self:
            if order.state == 'cancel':
                raise UserError(_(
                    'Order "%(order)s" is already cancelled.',
                    order=order.display_name,
                ))
            if order.state not in ('draft', 'sent', 'sale'):
                raise UserError(_(
                    'Cannot cancel "%(order)s" in its current state.',
                    order=order.display_name,
                ))
            posted = order._shahtaj_posted_customer_invoices()
            if posted:
                raise UserError(_(
                    'Cannot cancel "%(order)s": it already has posted invoice(s) %(invoices)s.',
                    order=order.display_name,
                    invoices=', '.join(posted.mapped('display_name')),
                ))
            delivered = order.order_line.filtered(
                lambda l: not l.display_type and l.qty_delivered > 0
            )
            if delivered:
                raise UserError(_(
                    'Cannot cancel "%(order)s": stock has already been delivered.',
                    order=order.display_name,
                ))
            jobs = order.shahtaj_dm_delivery_ids
            busy_jobs = jobs.filtered(
                lambda j: j.state in ('picked', 'partial', 'delivered', 'returned')
            )
            if busy_jobs:
                raise UserError(_(
                    'Cannot cancel "%(order)s": delivery is already in progress or completed.',
                    order=order.display_name,
                ))
            pending_jobs = jobs - busy_jobs
            tasks = pending_jobs.mapped('visit_task_id').filtered(
                lambda t: t.state not in ('completed', 'cancelled')
            )
            if tasks:
                tasks.with_context(shahtaj_system_visit_write=True).write({
                    'state': 'cancelled',
                })
            if pending_jobs:
                try:
                    with self.env.cr.savepoint():
                        pending_jobs.sudo().unlink()
                except Exception:
                    pass
            drafts = order.invoice_ids.filtered(
                lambda m: m.state == 'draft' and m.move_type == 'out_invoice'
            )
            if drafts:
                drafts.sudo().button_cancel()
            order.with_context(disable_cancel_warning=True).action_cancel()
            # Drop any leftover open jobs for this cancelled SO (listing safety net).
            leftover = order.shahtaj_dm_delivery_ids.filtered(
                lambda j: j.state in ('not_ready', 'ready')
            )
            if leftover:
                try:
                    with self.env.cr.savepoint():
                        leftover.sudo().unlink()
                except Exception:
                    pass
            self.env['shahtaj.activity.log'].log_business(
                operation='order.cancelled',
                name='Cancel order',
                related_record=order,
                message=_(
                    'Distributor %(user)s cancelled order %(order)s.',
                    user=self.env.user.name,
                    order=order.name,
                ),
            )
        return True

    def _shahtaj_user_can_reset_to_draft(self):
        user = self.env.user
        if user.has_group('shahtaj_oil.group_shahtaj_kpo') or user.has_group('shahtaj_oil.group_shahtaj_warehouse'):
            return False
        return (
            user.has_group('shahtaj_oil.group_shahtaj_manager')
            or user.has_group('shahtaj_oil.group_shahtaj_office_ops')
        )

    def action_shahtaj_reset_to_draft(self):
        """Return a live order to draft so the portal can edit lines and taxes."""
        if not self._shahtaj_user_can_reset_to_draft():
            raise AccessError(_('Only a distributor or manager can reset an order to draft.'))
        for order in self:
            if order.state == 'draft':
                continue
            if order.state not in ('sent', 'sale', 'cancel'):
                raise UserError(_(
                    'Cannot reset "%(order)s" to draft in its current state.',
                    order=order.display_name,
                ))
            posted = order._shahtaj_posted_customer_invoices()
            if posted:
                raise UserError(_(
                    'Cannot reset "%(order)s" to draft: it already has posted invoice(s) %(invoices)s.',
                    order=order.display_name,
                    invoices=', '.join(posted.mapped('display_name')),
                ))
            delivered = order.order_line.filtered(
                lambda l: not l.display_type and l.qty_delivered > 0
            )
            if delivered:
                raise UserError(_(
                    'Cannot reset "%(order)s" to draft: stock has already been delivered.',
                    order=order.display_name,
                ))
            jobs = order.shahtaj_dm_delivery_ids
            busy_jobs = jobs.filtered(
                lambda j: j.state in ('picked', 'partial', 'delivered', 'returned')
            )
            if busy_jobs:
                raise UserError(_(
                    'Cannot reset "%(order)s" to draft: delivery is already in progress or completed.',
                    order=order.display_name,
                ))
            if order.state != 'cancel':
                pending_jobs = jobs - busy_jobs
                if pending_jobs:
                    try:
                        with self.env.cr.savepoint():
                            pending_jobs.sudo().unlink()
                    except Exception:
                        pass
                drafts = order.invoice_ids.filtered(
                    lambda m: m.state == 'draft' and m.move_type == 'out_invoice'
                )
                if drafts:
                    drafts.sudo().button_cancel()
                order.with_context(disable_cancel_warning=True).action_cancel()
            order.action_draft()
            if order.state != 'draft':
                vals = {
                    'state': 'draft',
                    'signature': False,
                    'signed_by': False,
                    'signed_on': False,
                }
                if 'locked' in order._fields:
                    vals['locked'] = False
                order.write(vals)
            elif 'locked' in order._fields and order.locked:
                order.write({'locked': False})
            self.env['shahtaj.activity.log'].log_business(
                operation='order.reset_draft',
                name='Reset order to draft',
                related_record=order,
                message=_(
                    '%(user)s reset order %(order)s to draft.',
                    user=self.env.user.name,
                    order=order.name,
                ),
            )
        return True

    def action_shahtaj_open_reject_wizard(self):
        """Open wizard to enter rejection reason before cancelling."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Reject Order — %s', self.name),
            'res_model': 'shahtaj.order.reject.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_sale_order_id': self.id,
            },
        }

    @api.depends('shahtaj_order_booker_id')
    def _compute_shahtaj_delivery_man_id(self):
        Users = self.env['res.users'].sudo()
        booker_ids = self.mapped('shahtaj_order_booker_id').ids
        if not booker_ids:
            for order in self:
                order.shahtaj_delivery_man_id = False
            return
        delivery_men = Users.search([
            ('shahtaj_is_delivery_man', '=', True),
            ('shahtaj_assigned_booker_ids', 'in', booker_ids),
        ])
        booker_to_dm = {}
        for dm in delivery_men:
            for booker in dm.shahtaj_assigned_booker_ids:
                booker_to_dm.setdefault(booker.id, dm.id)
        for order in self:
            order.shahtaj_delivery_man_id = booker_to_dm.get(
                order.shahtaj_order_booker_id.id, False
            )

    @api.depends(
        'order_line.product_uom_qty',
        'order_line.qty_delivered',
        'order_line.product_id',
        'order_line.product_id.type',
        'state',
    )
    def _compute_shahtaj_delivery_status(self):
        # Intentionally do not depend on picking_ids: custom-portal distributors
        # lack stock.picking ACL, and qty_delivered already updates on validate.
        for order in self:
            storable_lines = order.order_line.filtered(
                lambda l: l.product_id and l.product_id.type == 'consu' and not l.display_type
            )
            if not storable_lines:
                order.shahtaj_delivery_status = 'no_stock'
                order.shahtaj_qty_to_deliver = 0.0
                continue
            ordered = sum(storable_lines.mapped('product_uom_qty'))
            delivered = sum(storable_lines.mapped('qty_delivered'))
            remaining = ordered - delivered
            order.shahtaj_qty_to_deliver = max(remaining, 0.0)
            if float_compare(remaining, 0.0, precision_digits=2) <= 0:
                order.shahtaj_delivery_status = (
                    'done' if float_compare(ordered, 0.0, precision_digits=2) > 0 else 'no_stock'
                )
            elif float_compare(delivered, 0.0, precision_digits=2) <= 0:
                order.shahtaj_delivery_status = 'pending'
            else:
                order.shahtaj_delivery_status = 'partial'

    @api.depends('shahtaj_dm_delivery_ids')
    def _compute_shahtaj_dm_delivery_count(self):
        for order in self:
            order.shahtaj_dm_delivery_count = len(order.shahtaj_dm_delivery_ids)

    def _shahtaj_posted_customer_invoices(self):
        self.ensure_one()
        return self.invoice_ids.filtered(
            lambda move: move.state == 'posted' and move.move_type == 'out_invoice'
        )

    def _shahtaj_require_posted_invoice_for_dm(self):
        """Jobs stay Waiting Invoice until a customer invoice is posted."""
        self.ensure_one()
        if not self._shahtaj_posted_customer_invoices():
            raise UserError(_(
                'Invoice and post %(order)s before assigning a delivery man. '
                'Stock cannot be picked until a customer invoice is posted.',
                order=self.display_name,
            ))

    shahtaj_has_qty_to_invoice = fields.Boolean(
        string='Has Qty To Invoice',
        compute='_compute_shahtaj_invoice_qty_flags',
        store=True,
        help='True when at least one product line still has qty_to_invoice > 0.',
    )
    shahtaj_is_partially_invoiced = fields.Boolean(
        string='Partially Invoiced',
        compute='_compute_shahtaj_invoice_qty_flags',
        store=True,
        help='True when some qty is already invoiced but invoiceable qty remains.',
    )

    @api.depends(
        'order_line.qty_invoiced',
        'order_line.qty_to_invoice',
        'order_line.display_type',
        'order_line.product_id',
        'invoice_status',
    )
    def _compute_shahtaj_invoice_qty_flags(self):
        for order in self:
            lines = order.order_line.filtered(
                lambda line: not line.display_type and line.product_id
            )
            has_remaining = any(line.qty_to_invoice > 0 for line in lines)
            has_invoiced = any(line.qty_invoiced > 0 for line in lines)
            order.shahtaj_has_qty_to_invoice = bool(lines and has_remaining)
            order.shahtaj_is_partially_invoiced = bool(
                lines and has_invoiced and has_remaining
            )

    def _shahtaj_prepare_lines_for_order_invoice(self):
        """Force ordered-qty policy and refresh stored qty_to_invoice on this SO."""
        self.ensure_one()
        templates = self.order_line.product_id.product_tmpl_id
        if templates:
            templates.sudo().write({'invoice_policy': 'order'})
        lines = self.order_line.filtered(lambda line: not line.display_type and line.product_id)
        if not lines:
            return lines
        if hasattr(lines, '_compute_qty_to_invoice'):
            lines._compute_qty_to_invoice()
            lines.flush_recordset(['qty_to_invoice'])
        else:
            for line in lines:
                if line.state in ('sale', 'done'):
                    line.qty_to_invoice = line.product_uom_qty - line.qty_invoiced
        return lines

    def _shahtaj_invoiceable_product_lines(self):
        """Product lines that still have qty left to invoice."""
        self.ensure_one()
        return self.order_line.filtered(
            lambda line: not line.display_type and line.product_id and line.qty_to_invoice > 0
        )

    def _shahtaj_assert_invoice_lines_linked(self, invoices):
        """Ensure customer invoice product lines are linked back to this SO."""
        self.ensure_one()
        for invoice in invoices:
            product_lines = invoice.invoice_line_ids.filtered(
                lambda line: not line.display_type and line.product_id
            )
            unlinked = product_lines.filtered(lambda line: not line.sale_line_ids)
            if unlinked:
                raise UserError(_(
                    'Cannot post invoice for %(order)s: line(s) %(lines)s are not '
                    'linked to the sales order. Fix the link or recreate the invoice.',
                    order=self.display_name,
                    lines=', '.join(unlinked.mapped('display_name')),
                ))

    def action_shahtaj_create_and_post_invoice(self):
        """Invoice remaining ordered qty and post — required before DM assign.

        Partial invoices (from Edit Invoice or elsewhere) stay valid: this method
        posts any draft customer invoices first, then creates a new linked invoice
        for whatever qty_to_invoice remains.
        """
        self.ensure_one()
        self._shahtaj_assert_not_cancelled()
        user = self.env.user
        warehouse_only = user.has_group('shahtaj_oil.group_shahtaj_warehouse') and not (
            user.has_group('shahtaj_oil.group_shahtaj_distributor_financial')
            or user.has_group('account.group_account_invoice')
            or user.has_group('base.group_system')
        )
        if not (
            user.has_group('shahtaj_oil.group_shahtaj_distributor_financial')
            or user.has_group('account.group_account_invoice')
            or user.has_group('base.group_system')
            or user.has_group('shahtaj_oil.group_shahtaj_warehouse')
        ):
            raise AccessError(_('You need financial access to create invoices.'))
        if self.state not in ('sale', 'done'):
            raise UserError(_('Confirm the sales order before invoicing.'))

        # Warehouse can dispatch and invoice, but has no accounting write ACL.
        order = self.sudo() if warehouse_only else self

        order._shahtaj_prepare_lines_for_order_invoice()
        result_invoices = self.env['account.move']

        drafts = order.invoice_ids.filtered(
            lambda move: move.state == 'draft' and move.move_type == 'out_invoice'
        )
        if drafts:
            order._shahtaj_assert_invoice_lines_linked(drafts)
            drafts.action_post()
            result_invoices |= drafts
            order._shahtaj_prepare_lines_for_order_invoice()

        if not order._shahtaj_invoiceable_product_lines():
            posted = order._shahtaj_posted_customer_invoices()
            if posted:
                # Invoiced qty already covers ordered (equal or higher via Edit Invoice).
                # Do not reopen the posted invoice as if Generate Invoice created a new one.
                raise UserError(_(
                    '%(order)s has no remaining quantity to invoice '
                    '(invoiced qty already covers the order). '
                    'Open the existing invoice from Customer Invoices if you need it.',
                    order=self.display_name,
                ))
            raise UserError(_(
                'No invoiceable quantity on %(order)s after switching to ordered quantities.',
                order=self.display_name,
            ))

        invoices = order._create_invoices(final=False)
        if not invoices:
            raise UserError(_(
                'No invoiceable quantity on %(order)s after switching to ordered quantities.',
                order=self.display_name,
            ))
        order._shahtaj_assert_invoice_lines_linked(invoices)
        invoices.action_post()
        result_invoices |= invoices
        return result_invoices.ids

    @api.depends(
        'shahtaj_dm_delivery_ids.delivery_man_id',
        'shahtaj_dm_delivery_ids.scheduled_date',
        'shahtaj_dm_delivery_ids.state',
    )
    def _compute_shahtaj_assigned_dm_id(self):
        for order in self:
            jobs = order.shahtaj_dm_delivery_ids.sorted('id')
            job = jobs[:1]
            order.shahtaj_assigned_dm_id = job.delivery_man_id if job else False
            order.shahtaj_dm_scheduled_date = job.scheduled_date if job else False

    def _shahtaj_jobs_for_delivery_day_edit(self):
        """Jobs that may receive a Planned Delivery Date change.

        Includes returned jobs (reschedule reopens a new pick cycle).
        Excludes fully delivered and jobs that still have leftover on the van.
        """
        self.ensure_one()
        return self.shahtaj_dm_delivery_ids.filtered(
            lambda j: j.state != 'delivered'
            and not j._shahtaj_is_active_loaded_trip_locked()
        )

    @api.depends(
        'shahtaj_dm_delivery_ids.scheduled_date',
        'shahtaj_dm_delivery_ids.state',
        'state',
        'shahtaj_delivery_status',
    )
    def _compute_shahtaj_planned_delivery_date(self):
        for order in self:
            # Prefer jobs Dist can still move; else any open / finished job date.
            editable = order._shahtaj_jobs_for_delivery_day_edit().sorted('id')
            open_jobs = order.shahtaj_dm_delivery_ids.filtered(
                lambda j: j.state != 'delivered',
            ).sorted('id')
            jobs = editable or open_jobs or order.shahtaj_dm_delivery_ids.sorted('id')
            order.shahtaj_planned_delivery_date = jobs[:1].scheduled_date if jobs else False

    @api.depends(
        'state',
        'shahtaj_delivery_status',
        'shahtaj_dm_delivery_ids.state',
        'shahtaj_dm_delivery_ids.scheduled_date',
        'shahtaj_dm_delivery_ids.delivery_man_id',
        'shahtaj_dm_delivery_ids.line_ids.qty_picked',
        'shahtaj_dm_delivery_ids.line_ids.qty_delivered',
    )
    def _compute_shahtaj_can_edit_delivery_plan(self):
        for order in self:
            if order.state not in ('sale', 'done'):
                order.shahtaj_can_edit_delivery_plan = False
                continue
            order.shahtaj_can_edit_delivery_plan = bool(
                order._shahtaj_jobs_for_delivery_day_edit()
            )

    def _inverse_shahtaj_planned_delivery_date(self):
        for order in self:
            if order.state not in ('sale', 'done'):
                raise UserError(_(
                    'Cannot change the planned delivery date for %(order)s — '
                    'confirm the order and assign delivery men first.',
                    order=order.display_name,
                ))
            open_jobs = order.shahtaj_dm_delivery_ids.filtered(
                lambda j: j.state != 'delivered',
            )
            if not open_jobs:
                raise UserError(_(
                    'No open delivery jobs to reschedule for %(order)s. '
                    'Fully delivered jobs stay closed.',
                    order=order.display_name,
                ))
            editable = order._shahtaj_jobs_for_delivery_day_edit()
            if not editable:
                raise UserError(_(
                    'Cannot change the planned delivery date for %(order)s — '
                    'leftover stock is still on the van. Return undelivered stock '
                    '(or Reset & Retry) before rescheduling.',
                    order=order.display_name,
                ))
            old_dates = ', '.join({
                str(d) for d in editable.mapped('scheduled_date') if d
            }) or '—'
            editable.with_context(shahtaj_skip_planning_log=True).write({
                'scheduled_date': order.shahtaj_planned_delivery_date,
            })
            self.env['shahtaj.activity.log'].log_business(
                operation='order.update',
                name='Order delivery date updated',
                related_record=order,
                message=(
                    f'{order.display_name}: Planned delivery '
                    f'{old_dates} → {order.shahtaj_planned_delivery_date or "—"}'
                ),
            )

    def action_shahtaj_assign_dm(self):
        """Open distributor wizard to assign or split this SO across DMs."""
        self.ensure_one()
        self._shahtaj_assert_not_cancelled()
        if self.state not in ('sale', 'done'):
            raise UserError(_(
                'Confirm the sales order before assigning a delivery man.'
            ))
        ctx = {
            'active_id': self.id,
            'active_ids': self.ids,
            'active_model': 'sale.order',
            'default_sale_order_id': self.id,
        }
        default_dm = self.env.context.get('shahtaj_default_delivery_man_id')
        if default_dm:
            ctx['shahtaj_default_delivery_man_id'] = default_dm
        return {
            'type': 'ir.actions.act_window',
            'name': _('Assign / Split Delivery — %s', self.name),
            'res_model': 'shahtaj.dm.assign.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': ctx,
        }

    def action_shahtaj_view_dm_deliveries(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('DM Jobs — %s', self.name),
            'res_model': 'shahtaj.dm.delivery',
            'view_mode': 'list,form',
            'domain': [('sale_order_id', '=', self.id)],
            'context': {'default_sale_order_id': self.id},
        }

    def action_shahtaj_mark_delivery(self):
        """Open wizard so distributor can validate full/partial delivery."""
        self.ensure_one()
        self._shahtaj_assert_not_cancelled()
        if self.state not in ('sale', 'done'):
            return False
        return {
            'type': 'ir.actions.act_window',
            'name': _('Mark Delivery — %s', self.name),
            'res_model': 'shahtaj.mark.delivery.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'active_id': self.id,
                'default_sale_order_id': self.id,
            },
        }

    def action_shahtaj_view_visit(self):
        self.ensure_one()
        if not self.shahtaj_visit_id:
            return False
        return {
            'type': 'ir.actions.act_window',
            'name': _('Shop Visit'),
            'res_model': 'shahtaj.visit',
            'res_id': self.shahtaj_visit_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _shahtaj_recompute_visit_targets(self):
        self.env['shahtaj.visit.target']._recompute_for_orders(self)

    @api.model
    def _shahtaj_empty_booker_day_summary(self):
        return {
            'orders': [],
            'order_count': 0,
            'total_value': 0.0,
            'total_weight_kg': 0.0,
            'parties': [],
            'products': [],
            'party_count': 0,
            'product_count': 0,
        }

    @api.model
    def _shahtaj_pkt_day_bounds(self, day):
        """Asia/Karachi calendar day as naive UTC datetimes (PKT = UTC+5, no DST)."""
        start_utc = datetime(day.year, day.month, day.day) - timedelta(hours=5)
        return start_utc, start_utc + timedelta(days=1)

    @api.model
    def shahtaj_booker_day_order_summary(self, booker_id, day_date):
        """Booker Performance: one-day order list + value/kg totals.

        Includes visit orders and distributor portal orders attributed to the
        booker. Each sale.order is counted once. Weight uses product kg/unit.
        Also returns compact party and product qty breakdowns for the same orders.
        Dist company record rules keep this scoped to the current distributor.
        """
        empty = self._shahtaj_empty_booker_day_summary()
        try:
            booker_id = int(booker_id or 0)
        except (TypeError, ValueError):
            return empty
        if not booker_id or not day_date:
            return empty
        try:
            day = fields.Date.to_date(day_date)
        except Exception:  # noqa: BLE001 — invalid portal date should not crash
            return empty
        if not day:
            return empty

        start_dt, end_dt = self._shahtaj_pkt_day_bounds(day)
        orders = self.search(
            [
                '|',
                ('shahtaj_order_booker_id', '=', booker_id),
                ('user_id', '=', booker_id),
                ('date_order', '>=', start_dt),
                ('date_order', '<', end_dt),
                ('state', 'in', ('draft', 'sent', 'sale', 'done')),
            ],
            order='date_order asc, id asc',
        )
        if not orders:
            return empty

        orders.mapped('partner_id')
        orders.mapped('create_uid')
        orders.mapped('shahtaj_visit_id')
        # Do not filter default_code in SQL: NULL codes are valid products and
        # `!= SHAHTAJ-LEGACY` would drop them from weight and qty totals.
        lines = self.env['sale.order.line'].search([
            ('order_id', 'in', orders.ids),
            ('product_id', '!=', False),
        ])
        lines.mapped('order_id')
        lines.mapped('product_id')
        lines.mapped('product_uom_id')
        sellable_lines = lines.filtered(
            lambda line: not line.display_type
            and line.product_id
            and line.product_id.default_code != 'SHAHTAJ-LEGACY'
        )
        products = sellable_lines.mapped('product_id')
        products.mapped('uom_id')
        kg_cache = {
            product.id: product._shahtaj_get_kg_per_unit()
            for product in products
        }

        kg_by_order = {order_id: 0.0 for order_id in orders.ids}
        party_map = {}
        product_map = {}

        for line in sellable_lines:
            qty = line.product_uom_qty or 0.0
            product = line.product_id
            line_uom = line.product_uom_id
            if line_uom and product.uom_id and line_uom != product.uom_id:
                try:
                    qty = line_uom._compute_quantity(
                        qty, product.uom_id, rounding_method='HALF-UP',
                    )
                except Exception:  # noqa: BLE001 — keep original qty if UoM convert fails
                    qty = line.product_uom_qty or 0.0
            weight_kg = qty * kg_cache.get(product.id, 0.0)
            kg_by_order[line.order_id.id] += weight_kg

            order = line.order_id
            partner = order.partner_id
            shop_id = partner.id if partner else 0
            shop_name = partner.display_name if partner else _('Unknown shop')
            uom_name = product.uom_id.name if product.uom_id else ''
            product_name = product.display_name or product.name or ''

            party = party_map.get(shop_id)
            if not party:
                party = {
                    'shop_id': shop_id or False,
                    'shop': shop_name,
                    'is_walk_in': bool(order.shahtaj_is_walk_in),
                    'order_ids': set(),
                    'weight_kg': 0.0,
                    'products': {},
                }
                party_map[shop_id] = party
            party['order_ids'].add(order.id)
            party['weight_kg'] += weight_kg
            party_product = party['products'].get(product.id)
            if not party_product:
                party_product = {
                    'product_id': product.id,
                    'product': product_name,
                    'qty': 0.0,
                    'uom': uom_name,
                    'weight_kg': 0.0,
                }
                party['products'][product.id] = party_product
            party_product['qty'] += qty
            party_product['weight_kg'] += weight_kg

            product_row = product_map.get(product.id)
            if not product_row:
                product_row = {
                    'product_id': product.id,
                    'product': product_name,
                    'qty': 0.0,
                    'uom': uom_name,
                    'weight_kg': 0.0,
                    'parties': {},
                }
                product_map[product.id] = product_row
            product_row['qty'] += qty
            product_row['weight_kg'] += weight_kg
            product_party = product_row['parties'].get(shop_id)
            if not product_party:
                product_party = {
                    'shop_id': shop_id or False,
                    'shop': shop_name,
                    'is_walk_in': bool(order.shahtaj_is_walk_in),
                    'qty': 0.0,
                    'weight_kg': 0.0,
                }
                product_row['parties'][shop_id] = product_party
            product_party['qty'] += qty
            product_party['weight_kg'] += weight_kg

        rows = []
        total_value = 0.0
        total_kg = 0.0
        for order in orders:
            amount = order.amount_total or 0.0
            weight_kg = kg_by_order.get(order.id, 0.0)
            total_value += amount
            total_kg += weight_kg
            if order.shahtaj_visit_id:
                source = 'visit'
                source_label = _('Shop visit')
            elif order.shahtaj_attribution == 'order_booker':
                source = 'portal_booker'
                source_label = _('Distributor entry')
            elif order.shahtaj_attribution == 'distributor':
                source = 'portal_distributor'
                source_label = _('Distributor-generated')
            else:
                source = 'direct'
                source_label = _('Direct')
            rows.append({
                'id': order.id,
                'name': order.name,
                'shop': order.partner_id.display_name if order.partner_id else '',
                'shop_id': order.partner_id.id if order.partner_id else False,
                'date_order': fields.Datetime.to_string(order.date_order) if order.date_order else '',
                'state': order.state,
                'amount_total': amount,
                'weight_kg': weight_kg,
                'source': source,
                'source_label': source_label,
                'is_walk_in': bool(order.shahtaj_is_walk_in),
                'entered_by': order.create_uid.display_name if order.create_uid else '',
            })

        parties = []
        for party in sorted(party_map.values(), key=lambda row: (row['shop'] or '').lower()):
            parties.append({
                'shop_id': party['shop_id'],
                'shop': party['shop'],
                'is_walk_in': party['is_walk_in'],
                'order_count': len(party['order_ids']),
                'product_count': len(party['products']),
                'weight_kg': party['weight_kg'],
                'products': sorted(
                    party['products'].values(),
                    key=lambda row: (row['product'] or '').lower(),
                ),
            })

        products_out = []
        for product_row in sorted(product_map.values(), key=lambda row: (row['product'] or '').lower()):
            products_out.append({
                'product_id': product_row['product_id'],
                'product': product_row['product'],
                'qty': product_row['qty'],
                'uom': product_row['uom'],
                'weight_kg': product_row['weight_kg'],
                'party_count': len(product_row['parties']),
                'parties': sorted(
                    product_row['parties'].values(),
                    key=lambda row: (row['shop'] or '').lower(),
                ),
            })

        return {
            'orders': rows,
            'order_count': len(rows),
            'total_value': total_value,
            'total_weight_kg': total_kg,
            'parties': parties,
            'products': products_out,
            'party_count': len(parties),
            'product_count': len(products_out),
        }

    def _shahtaj_sync_approval_state_from_lines(self):
        """Keep verification status aligned with discounts and credit on draft field orders.

        Once an order is already in the verification queue (``to_approve``), the entry
        reasons (discount / credit) and queue status stay frozen until Dist Approves or
        Rejects — Dist line edits must not clear or rewrite why it entered verification.
        New drafts and visits that are not yet queued still recompute normally.
        """
        for order in self:
            if order.state not in ('draft', 'sent'):
                continue
            if order.shahtaj_approval_state in ('approved', 'rejected'):
                continue
            # Entry reasons stay until Approve / Reject — do not recalculate on edits.
            if order.shahtaj_approval_state == 'to_approve':
                continue
            # Field visit orders (or other drafts that still need initial classification).
            if not order.shahtaj_visit_id:
                continue
            vals = order._shahtaj_field_order_approval_vals()
            write_vals = {}
            for key, value in vals.items():
                if order[key] != value:
                    write_vals[key] = value
            if write_vals:
                order.write(write_vals)

    def _shahtaj_check_bookable_qty(self):
        """Reject draft/sent orders that book more than warehouse bookable stock.

        Bookable = on-hand minus open visit carts and undelivered confirmed SOs.
        Visit-created orders exclude that visit's cart so place-order is not double-counted.
        """
        for order in self.filtered(lambda o: o.state in ('draft', 'sent')):
            exclude_visit_line_ids = (
                order.shahtaj_visit_id.line_ids.ids if order.shahtaj_visit_id else []
            )
            totals = {}
            for line in order.order_line.filtered(lambda l: l.product_id and not l.display_type):
                product = line.product_id
                qty = line.product_uom_qty
                line_uom = line.product_uom_id
                if line_uom and product.uom_id and line_uom != product.uom_id:
                    qty = line_uom._compute_quantity(
                        qty, product.uom_id, rounding_method='HALF-UP',
                    )
                totals[product] = totals.get(product, 0.0) + qty
            for product, total_qty in totals.items():
                product._check_shahtaj_bookable_qty(
                    total_qty,
                    exclude_visit_line_ids=exclude_visit_line_ids,
                )

    def action_confirm(self):
        pending_verification = self.filtered(
            lambda o: o.shahtaj_approval_state == 'to_approve'
            and o.state in ('draft', 'sent')
        )
        if pending_verification and not self.env.context.get('shahtaj_skip_credit_check'):
            raise UserError(_(
                'Order %(order)s requires distributor verification before it can be confirmed. '
                'Use "Approve Order" instead.',
                order=pending_verification[:1].display_name,
            ))
        if not self.env.context.get('shahtaj_skip_credit_check'):
            for order in self.filtered(lambda o: o.state in ('draft', 'sent')):
                partner = order.partner_id
                if not partner or not partner._shahtaj_credit_enforcement_applies():
                    continue
                snap = partner._shahtaj_get_credit_snapshot()
                if not snap['would_exceed']:
                    continue
                if order._shahtaj_user_is_distributor():
                    return order._shahtaj_action_open_credit_override_wizard('confirm')
                raise UserError(_(
                    'Credit limit exceeded for shop "%(shop)s". '
                    'Effective outstanding: %(effective).2f / Limit: %(limit).2f',
                    shop=partner.display_name,
                    effective=snap['effective_outstanding'],
                    limit=snap['credit_limit'],
                ))
        self._shahtaj_check_bookable_qty()
        return super().action_confirm()

    @api.model
    def _shahtaj_assert_shop_company(self, partner):
        """Direct shop orders must stay inside the current distributor company."""
        if self.env.context.get('shahtaj_skip_attribution_check'):
            return
        if partner and partner.company_id and partner.company_id != self.env.company:
            raise UserError(_(
                'This shop belongs to another distributor company.'
            ))

    @api.model
    def _shahtaj_user_must_set_attribution(self):
        """Office / distributor users must attribute direct (non-visit) shop orders."""
        if self.env.context.get('shahtaj_skip_attribution_check'):
            return False
        user = self.env.user
        if user._is_public():
            return False
        return (
            user.has_group('shahtaj_oil.group_shahtaj_office_ops')
            or user.has_group('shahtaj_oil.group_shahtaj_distributor')
            or user.has_group('shahtaj_oil.group_shahtaj_native_distributor_ui')
            or user.has_group('shahtaj_oil.group_shahtaj_manager')
        )

    @api.model
    def _shahtaj_partner_needs_attribution(self, partner):
        """Shop partners need attribution; walk-ins and non-shops do not."""
        if not partner:
            return False
        if partner.shahtaj_is_walk_in:
            return False
        return bool(partner.is_shahtaj_shop)

    @api.model
    def _shahtaj_prepare_attribution_vals(self, vals):
        """Normalize booker credit for visit vs distributor direct entry."""
        vals = dict(vals)
        visit_id = vals.get('shahtaj_visit_id')
        if visit_id:
            visit = self.env['shahtaj.visit'].browse(visit_id)
            booker = visit.order_booker_id
            if booker:
                vals['shahtaj_order_booker_id'] = booker.id
                vals['shahtaj_attribution'] = 'order_booker'
                vals.setdefault('user_id', booker.id)
            return vals

        partner = (
            self.env['res.partner'].browse(vals.get('partner_id'))
            if vals.get('partner_id') else False
        )
        if partner and not self._shahtaj_partner_needs_attribution(partner):
            return vals

        attribution = vals.get('shahtaj_attribution')
        if attribution == 'order_booker':
            booker_id = vals.get('shahtaj_order_booker_id')
            if booker_id:
                vals['user_id'] = booker_id
        elif attribution == 'distributor':
            vals['shahtaj_order_booker_id'] = False
            vals.setdefault('user_id', self.env.uid)
        return vals

    @api.model
    def _shahtaj_assert_manual_attribution(self, vals, existing=None):
        """Require attribution when a distributor creates/edits a direct shop order."""
        if not self._shahtaj_user_must_set_attribution():
            return
        visit_id = vals.get('shahtaj_visit_id')
        if visit_id is None and existing is not None:
            visit_id = existing.shahtaj_visit_id.id
        if visit_id:
            return

        partner = False
        if vals.get('partner_id'):
            partner = self.env['res.partner'].browse(vals['partner_id'])
        elif existing is not None:
            partner = existing.partner_id
        if not self._shahtaj_partner_needs_attribution(partner):
            return

        self._shahtaj_assert_shop_company(partner)

        attribution = vals.get('shahtaj_attribution')
        if attribution is None and existing is not None:
            attribution = existing.shahtaj_attribution
        if attribution not in ('order_booker', 'distributor'):
            raise UserError(_(
                'Select sales attribution: Order Booker or Distributor-generated.'
            ))

        booker_id = vals.get('shahtaj_order_booker_id')
        if 'shahtaj_order_booker_id' not in vals and existing is not None:
            booker_id = existing.shahtaj_order_booker_id.id
        if attribution == 'order_booker':
            if not booker_id:
                raise UserError(_(
                    'Select the Order Booker this sale should be credited to.'
                ))
            booker = self.env['res.users'].sudo().browse(booker_id)
            if (
                not booker.exists()
                or not booker.active
                or not booker.shahtaj_is_order_booker
            ):
                raise UserError(_('Selected user is not an active Order Booker.'))
            shop_company = partner.company_id
            if (
                shop_company
                and booker.company_id
                and booker.company_id != shop_company
            ):
                raise UserError(_(
                    'Selected Order Booker does not belong to this shop\'s distributor company.'
                ))
        elif attribution == 'distributor' and vals.get('shahtaj_order_booker_id'):
            # Distributor-generated must not keep a booker credit.
            vals['shahtaj_order_booker_id'] = False

    def _shahtaj_log_attribution_create(self):
        """Activity log: who entered the order and who it is credited to."""
        Log = self.env['shahtaj.activity.log']
        for order in self:
            if order.shahtaj_visit_id:
                continue
            if not order.shahtaj_attribution:
                continue
            if order.shahtaj_attribution == 'order_booker':
                credit = order.shahtaj_order_booker_id.display_name or _('Order Booker')
            else:
                credit = _('Distributor-generated')
            Log.log_business(
                operation='order.create',
                name='Sales order created',
                related_record=order,
                message=_(
                    '%(order)s created by %(creator)s. Sales attribution: %(credit)s.',
                    order=order.name,
                    creator=order.create_uid.display_name if order.create_uid else _('Unknown'),
                    credit=credit,
                ),
            )

    @api.onchange('shahtaj_attribution')
    def _onchange_shahtaj_attribution(self):
        if self.shahtaj_attribution == 'distributor':
            self.shahtaj_order_booker_id = False
            if not self.shahtaj_visit_id:
                self.user_id = self.env.user
        elif self.shahtaj_attribution == 'order_booker' and self.shahtaj_order_booker_id:
            self.user_id = self.shahtaj_order_booker_id

    @api.onchange('shahtaj_order_booker_id')
    def _onchange_shahtaj_order_booker_id(self):
        if (
            self.shahtaj_attribution == 'order_booker'
            and self.shahtaj_order_booker_id
            and not self.shahtaj_visit_id
        ):
            self.user_id = self.shahtaj_order_booker_id

    @api.onchange('shahtaj_visit_id')
    def _onchange_shahtaj_visit_id_attribution(self):
        if self.shahtaj_visit_id and self.shahtaj_visit_id.order_booker_id:
            self.shahtaj_order_booker_id = self.shahtaj_visit_id.order_booker_id
            self.shahtaj_attribution = 'order_booker'
            self.user_id = self.shahtaj_visit_id.order_booker_id

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            vals = self._shahtaj_prepare_attribution_vals(vals)
            partner = (
                self.env['res.partner'].browse(vals['partner_id'])
                if vals.get('partner_id') else False
            )
            self._shahtaj_assert_shop_company(partner)
            self._shahtaj_assert_manual_attribution(vals)
            prepared.append(vals)
        orders = super().create(prepared)
        orders._shahtaj_check_bookable_qty()
        orders._shahtaj_recompute_visit_targets()
        try:
            orders._shahtaj_log_attribution_create()
        except Exception:  # noqa: BLE001 — activity log must never block order create
            pass
        # Direct distributor orders are not field check-ins / shop visits.
        return orders

    def write(self, vals):
        tracked_order_fields = {'date_order'}
        attribution_fields = {
            'shahtaj_attribution', 'shahtaj_order_booker_id', 'shahtaj_visit_id', 'partner_id',
        }
        user = self.env.user
        is_distributor = (
            user.has_group('shahtaj_oil.group_shahtaj_office_ops')
            and not user._is_public()
        )
        if tracked_order_fields.intersection(vals) and is_distributor:
            for order in self:
                if order.state not in ('draft', 'sent'):
                    raise UserError(_(
                        'Cannot change the order date on %(order)s after it is confirmed.',
                        order=order.display_name,
                    ))
            self.env['shahtaj.activity.log'].log_model_field_changes(
                self,
                operation='order.update',
                title='Sales order date updated',
                vals={k: vals[k] for k in tracked_order_fields if k in vals},
                field_labels={'date_order': 'Order Date'},
            )
        if attribution_fields.intersection(vals):
            for order in self:
                if order.shahtaj_approval_state == 'to_approve':
                    locked_vals = {
                        'partner_id': order.partner_id.id,
                        'shahtaj_visit_id': order.shahtaj_visit_id.id,
                        'shahtaj_attribution': order.shahtaj_attribution,
                        'shahtaj_order_booker_id': order.shahtaj_order_booker_id.id,
                    }
                    if any(
                        key in vals and (vals.get(key) or False) != (locked_vals[key] or False)
                        for key in locked_vals
                    ):
                        raise UserError(_(
                            'Cannot change the shop, sales attribution, or visit on %(order)s while it is waiting for verification.',
                            order=order.display_name,
                        ))
        if (
            attribution_fields.intersection(vals)
            and not self.env.context.get('shahtaj_skip_attribution_check')
        ):
            for order in self:
                partner = (
                    self.env['res.partner'].browse(vals['partner_id'])
                    if vals.get('partner_id') else order.partner_id
                )
                self._shahtaj_assert_shop_company(partner)
                if order.state not in ('draft', 'sent') and any(
                    k in vals for k in ('shahtaj_attribution', 'shahtaj_order_booker_id')
                ):
                    raise UserError(_(
                        'Cannot change sales attribution on %(order)s after it is confirmed.',
                        order=order.display_name,
                    ))
                order_vals = dict(vals)
                if order_vals.get('shahtaj_visit_id'):
                    order_vals.setdefault('partner_id', order.partner_id.id)
                    order_vals = self._shahtaj_prepare_attribution_vals(order_vals)
                elif (
                    'shahtaj_attribution' in order_vals
                    or 'shahtaj_order_booker_id' in order_vals
                ):
                    attr = order_vals.get('shahtaj_attribution', order.shahtaj_attribution)
                    if attr == 'order_booker':
                        booker_id = order_vals.get(
                            'shahtaj_order_booker_id',
                            order.shahtaj_order_booker_id.id,
                        )
                        if booker_id:
                            order_vals.setdefault('user_id', booker_id)
                    elif attr == 'distributor':
                        order_vals['shahtaj_order_booker_id'] = False
                        order_vals.setdefault('user_id', self.env.uid)
                self._shahtaj_assert_manual_attribution(order_vals, existing=order)
                for key in (
                    'shahtaj_order_booker_id', 'shahtaj_attribution', 'user_id',
                ):
                    if key in order_vals and key not in vals:
                        vals[key] = order_vals[key]
                if order_vals.get('shahtaj_attribution') == 'distributor':
                    vals['shahtaj_order_booker_id'] = False
        res = super().write(vals)
        if any(k in vals for k in (
            'state', 'date_order', 'create_uid', 'amount_total',
            'user_id', 'shahtaj_visit_id', 'shahtaj_order_booker_id',
            'shahtaj_attribution',
        )):
            self._shahtaj_recompute_visit_targets()
        return res

    def _shahtaj_distributor_needs_stock_sudo(self):
        """Office/KPO users may lack stock.picking ACL used by delivery fields."""
        if self.env.su:
            return False
        user = self.env.user
        if user.has_group('stock.group_stock_user'):
            return False
        return (
            user.has_group('shahtaj_oil.group_shahtaj_office_ops')
            or user.has_group('shahtaj_oil.group_shahtaj_kpo')
            or user.has_group('shahtaj_oil.group_shahtaj_warehouse')
        )

    def _compute_delivery_status(self):
        if self._shahtaj_distributor_needs_stock_sudo():
            return super(SaleOrder, self.sudo())._compute_delivery_status()
        return super()._compute_delivery_status()

    def _compute_picking_ids(self):
        if self._shahtaj_distributor_needs_stock_sudo():
            return super(SaleOrder, self.sudo())._compute_picking_ids()
        return super()._compute_picking_ids()

    def _compute_effective_date(self):
        if self._shahtaj_distributor_needs_stock_sudo():
            return super(SaleOrder, self.sudo())._compute_effective_date()
        return super()._compute_effective_date()

    def unlink(self):
        booker_ids = set()
        for order in self:
            if order.shahtaj_order_booker_id:
                booker_ids.add(order.shahtaj_order_booker_id.id)
            if order.user_id:
                booker_ids.add(order.user_id.id)
            if order.create_uid:
                booker_ids.add(order.create_uid.id)
        dates = [
            fields.Date.to_date(order.date_order)
            for order in self if order.date_order
        ]
        res = super().unlink()
        if booker_ids and dates:
            targets = self.env['shahtaj.visit.target'].search([
                ('order_booker_id', 'in', list(booker_ids)),
                ('date_start', '<=', max(dates)),
                ('date_end', '>=', min(dates)),
                ('target_type', 'in', [
                    'collective_qty', 'collective_weight', 'product_bundle',
                ]),
            ])
            if targets:
                targets._force_recompute_progress()
        return res


