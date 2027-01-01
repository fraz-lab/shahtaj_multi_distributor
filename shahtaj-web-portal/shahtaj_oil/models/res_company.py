# -*- coding: utf-8 -*-
"""Company-level Shahtaj GPS / field-ops settings."""
import json
from collections import defaultdict
from datetime import datetime, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import float_round

from .shahtaj_gps import DEFAULT_MAX_SHOP_DISTANCE_M, DEFAULT_MIN_SHOP_DISTANCE_M


class ResCompany(models.Model):
    _inherit = 'res.company'

    shahtaj_is_distributor_company = fields.Boolean(
        string='Is Distributor Company',
        default=False,
        index=True,
        help='When set, this company is a Shahtaj distributor tenant. '
             'Operational data (zones, shops, OB/DM, invoices) is scoped here. '
             'Never set on the database main / HQ company.',
    )
    shahtaj_distributor_code = fields.Char(
        string='Distributor Code',
        index=True,
        copy=False,
        help='Optional short code for the distributor (e.g. ISB-01).',
    )
    shahtaj_archived_user_ids = fields.Many2many(
        'res.users',
        'shahtaj_company_archived_user_rel',
        'company_id',
        'user_id',
        string='Users Archived With Distributor',
        copy=False,
        help='Dist staff deactivated by HQ archive, restored with the company.',
    )

    @api.model
    def _shahtaj_main_company(self):
        """Database HQ company (never a removable distributor tenant).

        Always sudo. Dist users only have read on their own company; portal/PO
        still need HQ for network logo and the singular HQ vendor. Elevated
        read here does not grant Dist write/manage on Headquarters.
        """
        main = self.env.ref('base.main_company', raise_if_not_found=False)
        if main:
            return main.sudo()
        return self.sudo().search([], limit=1, order='id')

    @api.model
    def _shahtaj_hq_vendor_partner(self):
        """Single network vendor: HQ / main company partner (supplier).

        Shahtaj is a singular manufacturer process — Dist POs always buy from HQ.
        Ensures supplier_rank so Dist partner rules can see the contact.
        Safe for every Dist (existing and newly created).
        """
        main = self._shahtaj_main_company()
        if not main or not main.partner_id:
            return self.env['res.partner']
        partner = main.partner_id.sudo()
        if partner.supplier_rank < 1:
            partner.write({'supplier_rank': 1})
        if partner.is_shahtaj_shop:
            partner.write({'is_shahtaj_shop': False})
        return partner

    @api.model
    def shahtaj_get_hq_vendor(self):
        """Portal/API: HQ vendor id/name for Dist PO default (only vendor)."""
        partner = self._shahtaj_hq_vendor_partner()
        if not partner:
            return False
        return {
            'id': partner.id,
            'name': partner.display_name or partner.name or 'Headquarters',
            'phone': partner.phone or '',
            'email': partner.email or '',
        }

    @api.model
    def _shahtaj_ensure_hq_vendor_setup(self):
        """Upgrade/init: mark HQ partner as the sole supplier and backfill products."""
        partner = self._shahtaj_hq_vendor_partner()
        if not partner:
            return True
        Template = self.env['product.template'].sudo().with_context(
            shahtaj_skip_catalog_guard=True,
            active_test=False,
        )
        Template.search([
            ('default_code', '!=', 'SHAHTAJ-LEGACY'),
            '|',
            ('shahtaj_vendor_id', '=', False),
            ('shahtaj_vendor_id', '!=', partner.id),
        ]).write({'shahtaj_vendor_id': partner.id})
        # Align HQ vendor pricelist with HQ catalog price for Dist POs.
        Template.search([
            ('default_code', '!=', 'SHAHTAJ-LEGACY'),
            ('sale_ok', '=', True),
        ])._sync_shahtaj_supplierinfo()
        # Dist POs buy from HQ. Multi-company defaults HQ vendor stock to
        # Inter-company transit, which leaves receipt qty at 0.
        self._shahtaj_ensure_all_hq_vendor_stock_locations()
        return True

    @api.model
    def _shahtaj_standard_partner_stock_locations(self):
        """Shared Vendors / Customers locations used by Dist HQ purchase flow."""
        supplier = self.env.ref(
            'stock.stock_location_suppliers',
            raise_if_not_found=False,
        )
        customer = self.env.ref(
            'stock.stock_location_customers',
            raise_if_not_found=False,
        )
        return supplier, customer

    def _shahtaj_ensure_hq_vendor_stock_locations(self):
        """Keep HQ vendor receipts on Vendors, not empty Inter-company transit.

        Odoo multi-company sets company partners' supplier/customer locations to
        Inter-company transit. Dist POs do not create a matching HQ delivery, so
        transit stays empty and receipt Done qty stays 0.
        """
        self.ensure_one()
        hq_partner = self._shahtaj_hq_vendor_partner()
        if not hq_partner:
            return True
        supplier, customer = self._shahtaj_standard_partner_stock_locations()
        if not supplier:
            return True
        vals = {'property_stock_supplier': supplier.id}
        if customer:
            vals['property_stock_customer'] = customer.id
        hq_partner.sudo().with_company(self).write(vals)
        return True

    @api.model
    def _shahtaj_ensure_all_hq_vendor_stock_locations(self):
        """Upgrade/create: HQ vendor stock locations for HQ and every Dist."""
        hq = self._shahtaj_main_company()
        if hq:
            hq._shahtaj_ensure_hq_vendor_stock_locations()
        Company = self.sudo().with_context(active_test=False)
        for company in Company.search(self._shahtaj_removable_distributor_domain()):
            company._shahtaj_ensure_hq_vendor_stock_locations()
        return True

    @api.model
    def _shahtaj_removable_distributor_domain(self):
        """Domain: Dist tenants only — excludes HQ / main company."""
        main = self._shahtaj_main_company()
        domain = [('shahtaj_is_distributor_company', '=', True)]
        if main:
            domain.append(('id', '!=', main.id))
        return domain

    @api.model
    def action_shahtaj_open_distributor_companies(self):
        """Manufacturer home: list Dist companies (incl. archived) — never HQ."""
        list_view = self.env.ref(
            'shahtaj_oil.view_shahtaj_distributor_company_list',
            raise_if_not_found=False,
        )
        form_view = self.env.ref(
            'shahtaj_oil.view_shahtaj_distributor_company_form',
            raise_if_not_found=False,
        )
        views = []
        if list_view:
            views.append((list_view.id, 'list'))
        if form_view:
            views.append((form_view.id, 'form'))
        action = {
            'type': 'ir.actions.act_window',
            'name': _('Distributor Companies'),
            'res_model': 'res.company',
            'view_mode': 'list,form',
            'domain': self._shahtaj_removable_distributor_domain(),
            'target': 'current',
            # Show archived Dist so Manufacturer can permanently delete after archive.
            'context': {
                'default_shahtaj_is_distributor_company': True,
                'active_test': False,
            },
        }
        if views:
            action['views'] = views
        return action
    shahtaj_min_shop_distance_m = fields.Float(
        string='Min Shop GPS Distance (m)',
        default=DEFAULT_MIN_SHOP_DISTANCE_M,
        help='Booker must be at least this many metres from the shop GPS. '
             'Use 0 to disable the minimum (recommended).',
    )
    shahtaj_max_shop_distance_m = fields.Float(
        string='Max Shop GPS Distance (m)',
        default=DEFAULT_MAX_SHOP_DISTANCE_M,
        help='Booker must be within this many metres of the shop GPS for '
             'check-in and place-order. Takes effect immediately on save.',
    )
    shahtaj_dm_overwrite_buttons = fields.Boolean(
        string='DM Overwrite Buttons',
        default=False,
        help='When enabled, show Mark Delivery, Pick Stock, and Return WH '
             'override actions in the portal DM Operations screens.',
    )
    shahtaj_legacy_invoice_auto = fields.Boolean(
        string='Auto Legacy Balance Invoices',
        default=False,
        help='When enabled, approving a shop can create a legacy-balance '
             'invoice (after user confirmation). Also unlocks the Settings '
             'batch generator for approved shops that still need an invoice. '
             'Keep OFF during migration imports.',
    )
    shahtaj_legacy_invoice_batch_size = fields.Integer(
        string='Legacy Invoice Batch Size',
        default=100,
        help='How many pending legacy invoices to create per Start click '
             '(recommended 50–200 on small servers).',
    )

    @api.constrains('shahtaj_min_shop_distance_m', 'shahtaj_max_shop_distance_m')
    def _check_shahtaj_shop_distance_limits(self):
        for company in self:
            min_m = company.shahtaj_min_shop_distance_m or 0.0
            max_m = company.shahtaj_max_shop_distance_m or 0.0
            if min_m < 0:
                raise ValidationError(_('Minimum shop GPS distance cannot be negative.'))
            if max_m < 10:
                raise ValidationError(_(
                    'Maximum shop GPS distance must be at least 10 metres.'
                ))
            if min_m > max_m:
                raise ValidationError(_(
                    'Minimum shop GPS distance cannot be greater than the maximum.'
                ))

    @api.model
    def _shahtaj_can_edit_company_settings(self):
        user = self.env.user
        return (
            user.has_group('base.group_system')
            or user.has_group('shahtaj_oil.group_shahtaj_office_ops')
        )

    @api.model
    def shahtaj_get_shop_distance_limits(self):
        """Return current company min/max metres (read live — no cache)."""
        company = self.env.company
        return {
            'min_m': company.shahtaj_min_shop_distance_m or 0.0,
            'max_m': (
                company.shahtaj_max_shop_distance_m
                or DEFAULT_MAX_SHOP_DISTANCE_M
            ),
        }

    @api.model
    def shahtaj_set_shop_distance_limits(self, min_m=None, max_m=None):
        """Portal/admin save — distributors and settings admins only."""
        if not self._shahtaj_can_edit_company_settings():
            raise AccessError(_(
                'Only distributors or administrators can change GPS distance settings.'
            ))
        company = self.env.company.sudo()
        vals = {}
        if min_m is not None:
            vals['shahtaj_min_shop_distance_m'] = float(min_m)
        if max_m is not None:
            vals['shahtaj_max_shop_distance_m'] = float(max_m)
        if vals:
            company.write(vals)
            self.env['shahtaj.activity.log'].log_business(
                operation='settings.gps_distance',
                name='GPS distance settings updated',
                related_record=company,
                message=_('min=%(min)s m, max=%(max)s m',
                          min=company.shahtaj_min_shop_distance_m,
                          max=company.shahtaj_max_shop_distance_m),
            )
        return self.shahtaj_get_shop_distance_limits()

    @api.model
    def shahtaj_get_dm_overwrite_buttons(self):
        """Return whether DM overwrite buttons are enabled for this company."""
        return {
            'enabled': bool(self.env.company.shahtaj_dm_overwrite_buttons),
        }

    @api.model
    def shahtaj_set_dm_overwrite_buttons(self, enabled=False):
        """Portal/admin save — distributors and settings admins only."""
        if not self._shahtaj_can_edit_company_settings():
            raise AccessError(_(
                'Only distributors or administrators can change DM overwrite settings.'
            ))
        company = self.env.company.sudo()
        value = bool(enabled)
        if company.shahtaj_dm_overwrite_buttons != value:
            company.write({'shahtaj_dm_overwrite_buttons': value})
            self.env['shahtaj.activity.log'].log_business(
                operation='settings.dm_overwrite_buttons',
                name='DM overwrite buttons updated',
                related_record=company,
                message=_('enabled=%s', value),
            )
        return self.shahtaj_get_dm_overwrite_buttons()

    @api.model
    def _shahtaj_legacy_invoice_pending_domain(self):
        """Approved shops that still need a legacy invoice.

        Use ``> 0`` (not ``!= 0``): Odoo ``!=`` on monetary fields also matches
        empty/NULL balances, which inflated Pending and made Start Batch create 0.
        """
        return [
            ('is_shahtaj_shop', '=', True),
            ('active', '=', True),
            ('shop_approval_state', '=', 'approved'),
            ('legacy_balance', '>', 0),
            ('legacy_balance_move_id', '=', False),
            ('company_id', '=', self.env.company.id),
        ]

    @api.model
    def _shahtaj_legacy_invoice_created_domain(self):
        """Shops that already have a legacy balance invoice linked."""
        return [
            ('is_shahtaj_shop', '=', True),
            ('legacy_balance_move_id', '!=', False),
            ('company_id', '=', self.env.company.id),
        ]

    @api.model
    def shahtaj_get_legacy_invoice_settings(self):
        """Portal/settings payload: toggle, batch size, and live counts."""
        company = self.env.company
        Partner = self.env['res.partner'].sudo()
        pending = Partner.search_count(self._shahtaj_legacy_invoice_pending_domain())
        created = Partner.search_count(self._shahtaj_legacy_invoice_created_domain())
        batch = company.shahtaj_legacy_invoice_batch_size or 100
        if batch < 1:
            batch = 1
        if batch > 500:
            batch = 500
        return {
            'enabled': bool(company.shahtaj_legacy_invoice_auto),
            'batch_size': batch,
            'pending_count': pending,
            'created_count': created,
        }

    @api.model
    def shahtaj_set_legacy_invoice_auto(self, enabled=False):
        """Enable/disable automatic legacy invoice flows for this company.

        Persists on ``res.company`` (current company). Portal Settings reloads
        this value on every visit — it is not browser/local state.
        """
        if not self._shahtaj_can_edit_company_settings():
            raise AccessError(_(
                'Only distributors or administrators can change legacy invoice settings.'
            ))
        company = self.env.company.sudo()
        value = bool(enabled)
        if company.shahtaj_legacy_invoice_auto != value:
            company.write({'shahtaj_legacy_invoice_auto': value})
            self.env['shahtaj.activity.log'].log_business(
                operation='settings.legacy_invoice_auto',
                name='Legacy invoice auto setting updated',
                related_record=company,
                message=_('enabled=%s', value),
            )
        # Fresh read for the portal (toggle must survive leave/re-enter Settings).
        company.invalidate_recordset(['shahtaj_legacy_invoice_auto'])
        return self.shahtaj_get_legacy_invoice_settings()

    @api.model
    def shahtaj_set_legacy_invoice_batch_size(self, batch_size=100):
        """Save batch size used by the Settings Start button."""
        if not self._shahtaj_can_edit_company_settings():
            raise AccessError(_(
                'Only distributors or administrators can change legacy invoice settings.'
            ))
        try:
            size = int(batch_size)
        except (TypeError, ValueError) as err:
            raise UserError(_('Batch size must be a whole number.')) from err
        if size < 1 or size > 500:
            raise UserError(_('Batch size must be between 1 and 500.'))
        company = self.env.company.sudo()
        if company.shahtaj_legacy_invoice_batch_size != size:
            company.write({'shahtaj_legacy_invoice_batch_size': size})
            self.env['shahtaj.activity.log'].log_business(
                operation='settings.legacy_invoice_batch_size',
                name='Legacy invoice batch size updated',
                related_record=company,
                message=_('batch_size=%s', size),
            )
        return self.shahtaj_get_legacy_invoice_settings()

    @api.model
    def shahtaj_run_legacy_invoice_batch(self, limit=None):
        """Create up to ``limit`` pending legacy invoices (Settings Start)."""
        if not self._shahtaj_can_edit_company_settings():
            raise AccessError(_(
                'Only distributors or administrators can generate legacy invoices.'
            ))
        company = self.env.company
        if not company.shahtaj_legacy_invoice_auto:
            raise UserError(_(
                'Turn on Auto Legacy Balance Invoices before generating invoices.'
            ))
        if limit is None:
            limit = company.shahtaj_legacy_invoice_batch_size or 100
        try:
            limit = int(limit)
        except (TypeError, ValueError) as err:
            raise UserError(_('Batch size must be a whole number.')) from err
        if limit < 1:
            raise UserError(_('Batch size must be at least 1.'))
        if limit > 500:
            limit = 500

        # Same sudo scope as the Settings counters (avoids empty batches when
        # record rules / company visibility hide shops from the UI user).
        Partner = self.env['res.partner'].sudo()
        pending = Partner.search(
            self._shahtaj_legacy_invoice_pending_domain(),
            limit=limit,
            order='id',
        )
        # Extra safety: only post shops that still qualify in Python terms.
        pending = pending._shahtaj_filter_legacy_invoice_candidates().filtered(
            lambda p: p.shop_approval_state == 'approved'
        )
        created_before = len(pending)
        if pending:
            pending.with_context(
                shahtaj_force_legacy_invoice=True,
            )._post_legacy_balance_entry()
        stats = self.shahtaj_get_legacy_invoice_settings()
        posted = created_before - Partner.search_count([
            ('id', 'in', pending.ids),
            ('legacy_balance_move_id', '=', False),
        ]) if pending else 0
        stats['batch_attempted'] = created_before
        stats['batch_posted'] = posted
        self.env['shahtaj.activity.log'].log_business(
            operation='settings.legacy_invoice_batch',
            name='Legacy invoice batch run',
            related_record=company,
            message=_('attempted=%(a)s posted=%(p)s pending_left=%(l)s',
                      a=created_before, p=posted, l=stats['pending_count']),
        )
        return stats

    def _shahtaj_get_default_expense_account(self):
        """Pick any active Expense account for operating expense posts."""
        self.ensure_one()
        Account = self.env['account.account'].with_company(self).sudo()
        account = Account.search([
            ('account_type', '=', 'expense'),
            ('company_ids', 'in', [self.id]),
        ], limit=1)
        if not account:
            account = Account.search([
                ('account_type', '=', 'expense'),
            ], limit=1)
        if not account:
            raise UserError(_(
                'No expense account found for %(company)s. '
                'Create an account with type Expense, or set an expense account '
                'on the expense category.',
                company=self.display_name,
            ))
        return account

    def _shahtaj_ensure_dm_accounting(self):
        """Ensure DM Wallet (101410), Van Stock (110200), and DMCASH journal exist and are configured."""
        self.ensure_one()
        from ..setup import accounting_setup
        return accounting_setup.ensure_dm_accounting(self).get(self.id, {})

    def _shahtaj_ensure_account(self, code, name, account_type, reconcile=False):
        """Find or create a company-scoped account. Codes are company-dependent."""
        self.ensure_one()
        Account = self.env['account.account'].sudo().with_company(self)
        account = Account.search([
            ('company_ids', 'in', [self.id]),
            ('code', '=', code),
        ], limit=1)
        if account:
            if reconcile and not account.reconcile:
                account.write({'reconcile': True})
            return account
        account = Account.with_context(active_test=False).search([
            ('company_ids', 'in', [self.id]),
            ('code', '=', code),
        ], limit=1)
        if account:
            if not account.active:
                account.write({'active': True})
            if reconcile and not account.reconcile:
                account.write({'reconcile': True})
            return account
        return Account.create({
            'name': name,
            'code': code,
            'account_type': account_type,
            'reconcile': reconcile,
            'company_ids': [(4, self.id)],
        })

    def _shahtaj_account_has_moves(self, account):
        self.ensure_one()
        if not account:
            return False
        return bool(self.env['account.move.line'].sudo().search_count([
            ('account_id', '=', account.id),
            ('company_id', '=', self.id),
        ], limit=1))

    def _shahtaj_bind_account_xmlid(self, xml_name, account):
        """Register chart xmlids so Community payments can resolve outstanding accounts."""
        self.ensure_one()
        if not account:
            return
        self.env['ir.model.data'].sudo()._update_xmlids([{
            'xml_id': f'account.{self.id}_{xml_name}',
            'record': account,
            'noupdate': True,
        }])

    def _shahtaj_dm_wallet_journal_codes(self):
        # Journal codes are size=5, so DMCASH is stored as DMCAS.
        return ('DMCAS', 'DMCASH')

    def _shahtaj_is_dm_wallet_journal(self, journal):
        if not journal:
            return False
        code = (journal.code or '').upper()
        if code in self._shahtaj_dm_wallet_journal_codes():
            return True
        return journal.type == 'cash' and (journal.name or '') == 'DM Cash Collections'

    def _shahtaj_dm_wallet_journal(self):
        """Find this company's DM wallet journal, including the truncated DMCAS code."""
        self.ensure_one()
        Journal = self.env['account.journal'].sudo().with_company(self)
        journal = Journal.search([
            ('company_id', '=', self.id),
            ('code', 'in', list(self._shahtaj_dm_wallet_journal_codes())),
        ], limit=1)
        if journal:
            return journal
        return Journal.search([
            ('company_id', '=', self.id),
            ('type', '=', 'cash'),
            ('name', '=', 'DM Cash Collections'),
        ], limit=1)

    def _shahtaj_ensure_basic_journals(self):
        """Create minimal sale/purchase/general/cash journals for a new distributor company."""
        self.ensure_one()
        Journal = self.env['account.journal'].sudo().with_company(self)

        income = self._shahtaj_ensure_account('400000', 'Product Sales', 'income')
        expense = self._shahtaj_ensure_account('600000', 'Cost of Goods', 'expense')
        bank = self._shahtaj_ensure_account('101200', 'Bank', 'asset_cash')
        cash = self._shahtaj_ensure_account('101100', 'Cash', 'asset_cash')
        receivable = self._shahtaj_ensure_account(
            '121000', 'Account Receivable', 'asset_receivable', reconcile=True,
        )
        payable = self._shahtaj_ensure_account(
            '211000', 'Account Payable', 'liability_payable', reconcile=True,
        )

        journal_specs = [
            ('INV', 'Customer Invoices', 'sale', income),
            ('BILL', 'Vendor Bills', 'purchase', expense),
            ('MISC', 'Miscellaneous Operations', 'general', False),
            ('CASH', 'Cash', 'cash', cash),
            ('BANK', 'Bank', 'bank', bank),
        ]
        for code, name, jtype, default_account in journal_specs:
            existing = Journal.search([
                ('company_id', '=', self.id),
                ('code', '=', code),
            ], limit=1)
            if existing:
                continue
            vals = {
                'name': name,
                'code': code,
                'type': jtype,
                'company_id': self.id,
            }
            # Pass liquidity defaults so Odoo does not auto-create 000001 / 000002.
            if default_account:
                vals['default_account_id'] = default_account.id
            Journal.create(vals)

        # Point company partner at receivable/payable when empty.
        partner = self.partner_id.with_company(self).sudo()
        if receivable and not partner.property_account_receivable_id:
            partner.property_account_receivable_id = receivable
        if payable and not partner.property_account_payable_id:
            partner.property_account_payable_id = payable
        return True

    def _shahtaj_ensure_payment_accounts(self):
        """Complete Dist chart so invoices, PO bills, and payments can post.

        Community accounting needs outstanding receipts/payments. Dist CASH/BANK
        journals were created without those method accounts, so Pay failed with
        "No outstanding account could be found to make the payment".
        """
        self.ensure_one()
        if not self.shahtaj_is_distributor_company:
            return True

        income = self._shahtaj_ensure_account('400000', 'Product Sales', 'income')
        expense = self._shahtaj_ensure_account('600000', 'Cost of Goods', 'expense')
        cash = self._shahtaj_ensure_account('101100', 'Cash', 'asset_cash')
        bank = self._shahtaj_ensure_account('101200', 'Bank', 'asset_cash')
        receivable = self._shahtaj_ensure_account(
            '121000', 'Account Receivable', 'asset_receivable', reconcile=True,
        )
        payable = self._shahtaj_ensure_account(
            '211000', 'Account Payable', 'liability_payable', reconcile=True,
        )
        outstanding_in = self._shahtaj_ensure_account(
            '101403', 'Outstanding Receipts', 'asset_current', reconcile=True,
        )
        outstanding_out = self._shahtaj_ensure_account(
            '101404', 'Outstanding Payments', 'asset_current', reconcile=True,
        )
        transfer = self._shahtaj_ensure_account(
            '101701', 'Liquidity Transfer', 'asset_current', reconcile=True,
        )
        suspense = self._shahtaj_ensure_account(
            '101402', 'Bank Suspense Account', 'asset_current',
        )

        company_vals = {}
        if income and not self.income_account_id:
            company_vals['income_account_id'] = income.id
        if expense and not self.expense_account_id:
            company_vals['expense_account_id'] = expense.id
        if transfer and not self.transfer_account_id:
            company_vals['transfer_account_id'] = transfer.id
        if suspense and not self.account_journal_suspense_account_id:
            company_vals['account_journal_suspense_account_id'] = suspense.id
        if company_vals:
            self.sudo().write(company_vals)

        self._shahtaj_bind_account_xmlid(
            'account_journal_payment_debit_account_id', outstanding_in,
        )
        self._shahtaj_bind_account_xmlid(
            'account_journal_payment_credit_account_id', outstanding_out,
        )
        self._shahtaj_bind_account_xmlid('transfer_account_id', transfer)

        Journal = self.env['account.journal'].sudo().with_company(self)
        journals = Journal.search([('company_id', '=', self.id)])
        auto_codes = {'000001', '000002'}
        for journal in journals:
            vals = {}
            if journal.code == 'INV' and income and not journal.default_account_id:
                vals['default_account_id'] = income.id
            elif journal.code == 'BILL' and expense and not journal.default_account_id:
                vals['default_account_id'] = expense.id
            elif journal.type in ('bank', 'cash') and not self._shahtaj_is_dm_wallet_journal(journal):
                target = cash if journal.type == 'cash' else bank
                current = journal.default_account_id
                current_code = current.with_company(self).code if current else ''
                unused_auto = (
                    current
                    and current_code in auto_codes
                    and not self._shahtaj_account_has_moves(current)
                )
                if target and (not current or unused_auto):
                    vals['default_account_id'] = target.id
                if suspense and not journal.suspense_account_id:
                    vals['suspense_account_id'] = suspense.id
            elif self._shahtaj_is_dm_wallet_journal(journal) and suspense and not journal.suspense_account_id:
                vals['suspense_account_id'] = suspense.id
            if vals:
                journal.write(vals)

            if journal.type not in ('bank', 'cash') or self._shahtaj_is_dm_wallet_journal(journal):
                continue
            for line in journal.inbound_payment_method_line_ids:
                if outstanding_in and not line.payment_account_id:
                    line.write({'payment_account_id': outstanding_in.id})
            for line in journal.outbound_payment_method_line_ids:
                if outstanding_out and not line.payment_account_id:
                    line.write({'payment_account_id': outstanding_out.id})

        hq_partner = self._shahtaj_hq_vendor_partner()
        if hq_partner:
            hq_vals = {}
            hq_in_company = hq_partner.with_company(self).sudo()
            if receivable and not hq_in_company.property_account_receivable_id:
                hq_vals['property_account_receivable_id'] = receivable.id
            if payable and not hq_in_company.property_account_payable_id:
                hq_vals['property_account_payable_id'] = payable.id
            if hq_vals:
                hq_in_company.write(hq_vals)
        return True

    def _shahtaj_ensure_product_category_accounts(self):
        """Give this Dist income/expense accounts so vendor bills can post.

        HQ catalog products use the shared Shahtaj category. Those account
        properties are company-dependent, so each Dist needs its own 400000 /
        600000 links or Create Bill fails with a missing account.
        """
        self.ensure_one()
        Account = self.env['account.account'].sudo().with_company(self)
        income = Account.search([
            ('company_ids', 'in', [self.id]),
            ('code', '=', '400000'),
        ], limit=1)
        expense = Account.search([
            ('company_ids', 'in', [self.id]),
            ('code', '=', '600000'),
        ], limit=1)
        company_vals = {}
        if income and not self.income_account_id:
            company_vals['income_account_id'] = income.id
        if expense and not self.expense_account_id:
            company_vals['expense_account_id'] = expense.id
        if company_vals:
            self.sudo().write(company_vals)
        category = self.env['product.template']._get_shahtaj_default_category()
        if not category:
            return True
        categ = category.sudo().with_company(self)
        categ_vals = {}
        if income and not categ.property_account_income_categ_id:
            categ_vals['property_account_income_categ_id'] = income.id
        if expense and not categ.property_account_expense_categ_id:
            categ_vals['property_account_expense_categ_id'] = expense.id
        if categ_vals:
            categ.write(categ_vals)
        return True

    def _shahtaj_bootstrap_distributor_tenant(self):
        """Post-create setup for a new distributor company.

        Odoo 19 does not auto-create a warehouse for extra companies, so Dist
        PO / stock / DM / KPO / warehouse roles need this tenant kit.
        """
        self.ensure_one()
        return self._shahtaj_ensure_distributor_essentials()

    def _shahtaj_ensure_company_stock_locations(self):
        """Per-company transit / inventory / production / scrap locations (idempotent)."""
        self.ensure_one()
        company = self.sudo()
        Location = self.env['stock.location'].sudo()
        Sequence = self.env['ir.sequence'].sudo()
        if not company.internal_transit_location_id and hasattr(company, '_create_transit_location'):
            company._create_transit_location()
        if not Location.search([
            ('company_id', '=', company.id),
            ('usage', '=', 'inventory'),
            ('name', '=', 'Inventory adjustment'),
        ], limit=1) and hasattr(company, '_create_inventory_loss_location'):
            company._create_inventory_loss_location()
        if not Location.search([
            ('company_id', '=', company.id),
            ('usage', '=', 'production'),
        ], limit=1) and hasattr(company, '_create_production_location'):
            company._create_production_location()
        if not Location.search([
            ('company_id', '=', company.id),
            ('usage', '=', 'inventory'),
            ('name', '=', 'Scrap'),
        ], limit=1) and hasattr(company, '_create_scrap_location'):
            company._create_scrap_location()
        if not Sequence.search([
            ('company_id', '=', company.id),
            ('code', '=', 'stock.scrap'),
        ], limit=1) and hasattr(company, '_create_scrap_sequence'):
            company._create_scrap_sequence()
        return True

    def _shahtaj_ensure_distributor_warehouse(self):
        """Ensure this Dist company has a warehouse and Receipts/Delivery types.

        Warehouse = Dist stock place. Picking type / Deliver To = Receipts
        operation used by purchase orders. Not the same as product type.
        """
        self.ensure_one()
        Warehouse = self.env['stock.warehouse'].sudo().with_company(self)
        warehouse = Warehouse.search([('company_id', '=', self.id)], limit=1)
        if warehouse:
            return warehouse
        self._shahtaj_ensure_company_stock_locations()
        code = (self.shahtaj_distributor_code or 'WH')[:5].upper() or 'WH'
        name = _('%(company)s Warehouse', company=self.name or 'Distributor')
        warehouse = Warehouse.create({
            'name': name,
            'code': code,
            'company_id': self.id,
            'partner_id': self.partner_id.id,
        })
        return warehouse

    def _shahtaj_incoming_picking_type(self):
        """Receipts type for Dist POs (Deliver To)."""
        self.ensure_one()
        warehouse = self._shahtaj_ensure_distributor_warehouse()
        if warehouse and warehouse.in_type_id:
            return warehouse.in_type_id
        return self.env['stock.picking.type'].sudo().search([
            ('code', '=', 'incoming'),
            ('warehouse_id.company_id', '=', self.id),
        ], limit=1)

    def _shahtaj_ensure_distributor_essentials(self):
        """Tenant kit for Dist domain and its roles (Dist, Manager, KPO, WH, OB, DM).

        - Own warehouse + Receipts / Delivery / Internal picking types
        - Sale/purchase/cash journals and receivable/payable
        - Outstanding, transfer, and suspense accounts so Pay can post
        - DM wallet, van stock account, DMCASH journal
        - Credit limit flag used by shop credit
        """
        self.ensure_one()
        if not self.shahtaj_is_distributor_company:
            return True
        self._shahtaj_ensure_company_stock_locations()
        self._shahtaj_ensure_distributor_warehouse()
        self._shahtaj_ensure_basic_journals()
        self._shahtaj_ensure_product_category_accounts()
        self._shahtaj_ensure_dm_accounting()
        self._shahtaj_ensure_payment_accounts()
        if not self.account_use_credit_limit:
            self.sudo().write({'account_use_credit_limit': True})
        if self.partner_id and not self.partner_id.company_id:
            self.partner_id.sudo().write({'company_id': self.id})
        self._shahtaj_ensure_hq_vendor_stock_locations()
        self._shahtaj_ensure_dm_van_parent()
        self._shahtaj_rehome_distributor_dm_vans()
        self._shahtaj_ensure_distributor_taxes()
        return True

    def _shahtaj_ensure_tax_accounts(self):
        """Dist needs tax accounts so copied HQ taxes can post on Dist invoices."""
        self.ensure_one()
        sale_account = self._shahtaj_ensure_account(
            '252000', 'Tax Received', 'liability_current',
        )
        purchase_account = self._shahtaj_ensure_account(
            '142000', 'Tax Paid', 'asset_current',
        )
        return sale_account, purchase_account

    def _shahtaj_ensure_tax_group(self, country=None):
        """Return a tax group for this company and country, creating one when needed."""
        self.ensure_one()
        Group = self.env['account.tax.group'].sudo().with_company(self)
        country = country or self.account_fiscal_country_id or self.partner_id.country_id or self.country_id
        domain = [('company_id', '=', self.id)]
        group = Group.browse()
        if country:
            group = Group.search(domain + [('country_id', '=', country.id)], limit=1)
        if not group:
            group = Group.search(domain + [('country_id', '=', False)], limit=1)
            if group and country:
                group.write({'country_id': country.id})
        if group:
            return group
        return Group.create({
            'name': 'Taxes',
            'company_id': self.id,
            'country_id': country.id if country else False,
        })

    def _shahtaj_bind_copied_tax_accounts(self, tax):
        """Point Dist tax repartition lines at this company's tax accounts."""
        self.ensure_one()
        sale_account, purchase_account = self._shahtaj_ensure_tax_accounts()
        if tax.type_tax_use == 'purchase':
            account = purchase_account
        elif tax.type_tax_use == 'sale':
            account = sale_account
        else:
            return
        if not account:
            return
        lines = (
            tax.invoice_repartition_line_ids | tax.refund_repartition_line_ids
        ).filtered(lambda line: line.repartition_type == 'tax')
        if lines:
            lines.sudo().write({'account_id': account.id})

    def _shahtaj_ensure_distributor_taxes(self):
        """Copy HQ tax definitions onto this Dist company so orders can use them.

        Dist companies are independent of HQ, so HQ taxes cannot be applied on
        Dist sales. Each Dist keeps a matching copy and can still change the
        tax on an order or invoice.
        """
        self.ensure_one()
        if not self.shahtaj_is_distributor_company:
            return self.env['account.tax']
        hq = self._shahtaj_main_company()
        if not hq:
            return self.env['account.tax']
        self._shahtaj_ensure_tax_group()
        self._shahtaj_ensure_tax_accounts()
        Tax = self.env['account.tax'].sudo().with_context(
            active_test=False,
            shahtaj_syncing_distributor_taxes=True,
        )
        copies = Tax.browse()
        for hq_tax in Tax._shahtaj_hq_taxes():
            copy = Tax.search([
                ('company_id', '=', self.id),
                ('shahtaj_source_tax_id', '=', hq_tax.id),
            ], limit=1)
            vals = {
                'name': hq_tax.name,
                'amount': hq_tax.amount,
                'amount_type': hq_tax.amount_type,
                'type_tax_use': hq_tax.type_tax_use,
                'active': hq_tax.active,
                'price_include_override': hq_tax.price_include_override,
                'tax_scope': hq_tax.tax_scope,
            }
            if copy:
                copy.write(vals)
            else:
                country = (
                    self.account_fiscal_country_id
                    or self.partner_id.country_id
                    or hq_tax.country_id
                )
                tax_group = self._shahtaj_ensure_tax_group(country)
                copy = Tax.with_company(self).create({
                    **vals,
                    'company_id': self.id,
                    'country_id': country.id if country else hq_tax.country_id.id,
                    'tax_group_id': tax_group.id if tax_group else False,
                    'shahtaj_source_tax_id': hq_tax.id,
                })
            self._shahtaj_bind_copied_tax_accounts(copy)
            copies |= copy
        return copies

    @api.model
    def _shahtaj_sync_all_distributor_taxes(self):
        """Upgrade/create: copy HQ taxes to every Dist and realign catalog taxes."""
        Company = self.sudo().with_context(active_test=False)
        hq = self._shahtaj_main_company()
        if hq:
            hq._shahtaj_ensure_tax_group()
        for company in Company.search([('shahtaj_is_distributor_company', '=', True)]):
            company._shahtaj_ensure_distributor_taxes()
        self.env['product.template'].sudo()._shahtaj_realign_shared_product_taxes()
        return True

    def _shahtaj_ensure_dm_van_parent(self):
        """Per-Dist transit parent for DM vans. Never reuse the HQ Delivery Vans location.

        Dist DMs only have their own company, so a van under HQ company is unreadable
        and pickup fails. Safe for existing and newly created distributors.
        """
        self.ensure_one()
        Location = self.env['stock.location'].sudo().with_company(self)
        if not self.shahtaj_is_distributor_company:
            return Location.browse()
        warehouse = self._shahtaj_ensure_distributor_warehouse()
        parent = Location.search([
            ('company_id', '=', self.id),
            ('name', '=', 'Delivery Vans'),
            ('usage', '=', 'transit'),
        ], limit=1)
        parent_vals = {
            'name': 'Delivery Vans',
            'usage': 'transit',
            'company_id': self.id,
        }
        if warehouse and warehouse.view_location_id:
            parent_vals['location_id'] = warehouse.view_location_id.id
        if not parent:
            parent = Location.create(parent_vals)
        elif warehouse and warehouse.view_location_id and parent.location_id != warehouse.view_location_id:
            parent.write({'location_id': warehouse.view_location_id.id})
        acc_info = self._shahtaj_ensure_dm_accounting()
        van_stock_acc = acc_info.get('van_stock_acc')
        if van_stock_acc and hasattr(parent, 'valuation_account_id') and parent.valuation_account_id != van_stock_acc:
            parent.write({'valuation_account_id': van_stock_acc.id})
        return parent

    def _shahtaj_rehome_distributor_dm_vans(self):
        """Move this Dist's DM vans under the Dist Delivery Vans parent."""
        self.ensure_one()
        if not self.shahtaj_is_distributor_company:
            return True
        parent = self._shahtaj_ensure_dm_van_parent()
        if not parent:
            return True
        Location = self.env['stock.location'].sudo().with_company(self)
        vans = Location.search([
            ('company_id', '=', self.id),
            ('usage', '=', 'transit'),
            ('name', '=like', 'Van - %'),
            ('id', '!=', parent.id),
        ])
        for van in vans:
            if van.location_id != parent:
                van.write({'location_id': parent.id})
        Delivery = self.env['shahtaj.dm.delivery'].sudo()
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        dm_group = self.env.ref('shahtaj_oil.group_shahtaj_delivery_man', raise_if_not_found=False)
        if dm_group:
            dms = Users.search([
                ('company_id', '=', self.id),
                ('group_ids', 'in', [dm_group.id]),
            ])
            for dm in dms:
                Delivery.with_company(self)._ensure_van_location_for_dm(dm)
        jobs = Delivery.search([
            ('company_id', '=', self.id),
            ('van_location_id', '!=', False),
        ])
        for job in jobs:
            van = job.van_location_id
            if van and van.company_id.id != self.id:
                replacement = Delivery.with_company(self)._ensure_van_location_for_dm(job.delivery_man_id)
                if replacement:
                    job.van_location_id = replacement.id
        return True

    @api.model
    def _shahtaj_ensure_all_distributor_essentials(self):
        """Upgrade/init: backfill warehouse and accounting kit on every Dist."""
        Company = self.sudo().with_context(active_test=False)
        dists = Company.search(self._shahtaj_removable_distributor_domain())
        for company in dists:
            company._shahtaj_ensure_distributor_essentials()
        self._shahtaj_ensure_all_hq_vendor_stock_locations()
        self.env['purchase.order'].sudo()._shahtaj_fix_zero_dist_po_prices()
        self.env['stock.picking'].sudo()._shahtaj_fix_open_distributor_po_receipts()
        return True

    @api.model
    def shahtaj_get_hq_purchase_prices(self, product_ids=None):
        """Dist PO: HQ catalog purchase prices (HQ company cost), not Dist AVCO."""
        hq = self._shahtaj_main_company()
        if not hq:
            return {}
        Product = self.env['product.product'].sudo().with_company(hq)
        domain = [('id', 'in', list(product_ids))] if product_ids else []
        products = Product.search(domain) if domain else Product.browse()
        if not product_ids:
            return {}
        return {
            str(product.id): product.standard_price or 0.0
            for product in products
        }

    def _shahtaj_assert_distributor_tenant(self):
        """Guard: only Shahtaj distributor companies (never the DB main company)."""
        self.ensure_one()
        main = self._shahtaj_main_company()
        if main and self.id == main.id:
            raise UserError(_(
                'The main / HQ company cannot be archived or deleted as a distributor. '
                'Only extra distributor companies created via Create Distributor can be removed.'
            ))
        if not self.shahtaj_is_distributor_company:
            raise UserError(_(
                '"%(name)s" is not marked as a Shahtaj distributor company. '
                'Open the company, enable "Is Distributor Company", then retry — '
                'or pick a company from Distributor Companies.',
                name=self.display_name,
            ))
        # Count ALL companies including archived. Archive sets active=False, so a
        # plain search_count([]) would wrongly treat archived Dist as "gone" and
        # block permanent delete with "only company in the database".
        other = self.env['res.company'].sudo().with_context(active_test=False).search_count([
            ('id', '!=', self.id),
        ])
        if other < 1:
            raise UserError(_(
                'Cannot remove the only company in the database. '
                'Keep HQ (main company) and create distributors as extra companies.'
            ))

    def write(self, vals):
        """Manufacturer may edit Dist identity fields without currency/accounting ACL.

        Internal teardown uses ``sudo()`` (``env.su``) and must not be filtered.
        """
        if self.env.su:
            return super().write(vals)
        user = self.env.user
        is_mfg = user.has_group('shahtaj_oil.group_shahtaj_manufacturer')
        is_admin = user.has_group('base.group_system')
        if is_mfg and not is_admin:
            allowed = {
                'name', 'phone', 'email', 'website',
                'shahtaj_is_distributor_company', 'shahtaj_distributor_code',
                'shahtaj_min_shop_distance_m', 'shahtaj_max_shop_distance_m',
                'shahtaj_dm_overwrite_buttons', 'shahtaj_legacy_invoice_auto',
                'shahtaj_legacy_invoice_batch_size', 'active',
            }
            # Drop accounting/currency noise from the native company form.
            vals = {k: v for k, v in vals.items() if k in allowed}
            if not vals:
                return True
            # Elevate safe Dist fields so Manufacturer never needs
            # Accounting Administrator / res.currency write rights.
            return super(ResCompany, self.sudo()).write(vals)
        return super().write(vals)

    def _shahtaj_distributor_users(self):
        """Users whose home company is this distributor (staff + Dist admin)."""
        self.ensure_one()
        return self.env['res.users'].sudo().with_context(active_test=False).search([
            ('company_id', '=', self.id),
            ('id', 'not in', [self.env.ref('base.user_root').id, self.env.ref('base.user_admin').id]),
        ])

    def _shahtaj_detach_company_from_all_users(self):
        """Remove this company from allowed companies; fix home company if needed."""
        self.ensure_one()
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        fallback = (
            self.env.ref('base.main_company', raise_if_not_found=False)
            or Users.env.company
        )
        if fallback.id == self.id:
            fallback = self.env['res.company'].sudo().search(
                [('id', '!=', self.id)], limit=1, order='id',
            )
        linked = Users.search([('company_ids', 'in', self.id)])
        for user in linked:
            remaining = user.company_ids.filtered(lambda c: c.id != self.id)
            vals = {'company_ids': [(3, self.id)]}
            if user.company_id.id == self.id:
                vals['company_id'] = (remaining[:1] or fallback).id
            user.write(vals)

    def _shahtaj_archive_distributor(self):
        """Soft-remove (recommended): deactivate Dist staff + archive company.

        Dist admin / OB / DM / office users with this home company cannot log in
        (active=False). Company is inactive so it drops out of normal Dist ops.
        Data is kept for audit; use permanent delete later if needed.
        """
        self.ensure_one()
        self._shahtaj_assert_distributor_tenant()
        users = self._shahtaj_distributor_users()
        # Remember staff before detach rewrites their home company.
        self.sudo().write({'shahtaj_archived_user_ids': [(6, 0, users.ids)]})
        if users:
            users.write({'active': False})
        self._shahtaj_detach_company_from_all_users()
        self.sudo().write({'active': False})
        self.env['shahtaj.activity.log'].sudo().log_business(
            operation='distributor.archive',
            name='Distributor company archived',
            related_record=self,
            message=_(
                'Archived distributor %(company)s (%(n)s users deactivated)',
                company=self.name,
                n=len(users),
            ),
        )
        return True

    def _shahtaj_assert_manufacturer_manage(self, action='manage'):
        user = self.env.user
        if user.has_group('base.group_system') or user.has_group(
            'shahtaj_oil.group_shahtaj_manufacturer'
        ):
            return
        raise AccessError(_(
            'Only Manufacturer or Administrators can %(action)s distributors.',
            action=action,
        ))

    def _shahtaj_legacy_archived_distributor_users(self):
        """Recover Dist staff archived before user ids were stored.

        Archive detaches the Dist and moves home company to HQ, so company_id
        can no longer find them. Use this only when exactly one Dist is archived.
        """
        self.ensure_one()
        Company = self.env['res.company'].sudo().with_context(active_test=False)
        archived = Company.search([
            ('shahtaj_is_distributor_company', '=', True),
            ('active', '=', False),
        ])
        if len(archived) != 1 or archived.id != self.id:
            return self.env['res.users']
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        skip_ids = [
            self.env.ref('base.user_root').id,
            self.env.ref('base.user_admin').id,
        ]
        candidates = Users.search([
            ('active', '=', False),
            ('share', '=', False),
            ('id', 'not in', skip_ids),
            '|', '|',
            ('shahtaj_is_distributor', '=', True),
            ('shahtaj_is_order_booker', '=', True),
            ('shahtaj_is_delivery_man', '=', True),
        ])
        return candidates.filtered(
            lambda user: not user.company_ids.filtered(
                lambda company: company.shahtaj_is_distributor_company and company.active
            )
        )

    def _shahtaj_restore_distributor(self):
        """Reactivate an archived Dist company, its staff, and HQ company links."""
        self.ensure_one()
        self._shahtaj_assert_manufacturer_manage('restore')
        company = self.sudo().with_context(active_test=False)
        company._shahtaj_assert_distributor_tenant()
        if company.active:
            raise UserError(_(
                '"%(name)s" is already active.',
                name=company.display_name,
            ))
        users = company.shahtaj_archived_user_ids.sudo().with_context(active_test=False)
        if not users:
            users = company._shahtaj_legacy_archived_distributor_users()
        company.write({'active': True})
        for user in users:
            user.sudo().write({
                'active': True,
                'company_id': company.id,
                'company_ids': [(6, 0, [company.id])],
            })
        company._shahtaj_relink_hq_distributor_managers()
        company.write({'shahtaj_archived_user_ids': [(5, 0, 0)]})
        self.env['shahtaj.activity.log'].sudo().log_business(
            operation='distributor.restore',
            name='Distributor company restored',
            related_record=company,
            message=_(
                'Restored distributor %(company)s (%(n)s users reactivated)',
                company=company.name,
                n=len(users),
            ),
        )
        return True

    def _shahtaj_relink_hq_distributor_managers(self):
        """Give HQ manufacturer / admin users access to this Dist again."""
        self.ensure_one()
        Users = self.env['res.users'].sudo()
        groups = self.env['res.groups']
        manufacturer = self.env.ref(
            'shahtaj_oil.group_shahtaj_manufacturer',
            raise_if_not_found=False,
        )
        admin_group = self.env.ref('base.group_system', raise_if_not_found=False)
        if manufacturer:
            groups |= manufacturer
        if admin_group:
            groups |= admin_group
        if not groups:
            return
        managers = Users.search([('group_ids', 'in', groups.ids)])
        if managers:
            managers.write({'company_ids': [(4, self.id)]})

    @api.model
    def _shahtaj_link_hq_managers_to_all_distributors(self):
        """Keep Settings admins and HQ users on every active Dist company.

        Create Distributor used to link only Manufacturer users and the creator.
        Administrator then lacked Dist companies, so Dist company contacts
        raised a multi-company AccessError on Users / Companies.
        Archived Dist companies stay detached until restore.
        """
        distributors = self.sudo().search(
            self._shahtaj_removable_distributor_domain() + [('active', '=', True)]
        )
        for company in distributors:
            company._shahtaj_relink_hq_distributor_managers()
        return True

    def action_shahtaj_restore_distributor(self):
        """Native HQ: restore an archived distributor company."""
        self.ensure_one()
        company = self.sudo().with_context(active_test=False)
        company._shahtaj_restore_distributor()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Distributor'),
                'message': _('Distributor "%s" restored.', company.name),
                'type': 'success',
                'sticky': False,
                'next': self.env['res.company'].action_shahtaj_open_distributor_companies(),
            },
        }

    def _shahtaj_clear_partner_account_properties(self):
        """Clear receivable/payable (and similar) props that block account unlink.

        Create bootstrap sets company partner AR/AP → those accounts cannot be
        deleted until the partner properties are cleared for this company.
        """
        self.ensure_one()
        Partner = self.env['res.partner'].sudo().with_context(active_test=False)
        partners = Partner.search([
            '|',
            ('id', '=', self.partner_id.id),
            ('company_id', '=', self.id),
        ])
        # Always include company commercial partner.
        partners |= self.partner_id.sudo()
        clear_vals = {}
        for fname in (
            'property_account_receivable_id',
            'property_account_payable_id',
            'property_stock_customer',
            'property_stock_supplier',
        ):
            if fname in Partner._fields:
                clear_vals[fname] = False
        if not clear_vals:
            return
        for partner in partners:
            partner.with_company(self).write(clear_vals)

    def _shahtaj_delete_distributor_ops_data(self):
        """Remove Shahtaj operational rows owned by this company."""
        self.ensure_one()
        # Visits / tasks / schedules / targets / DM jobs first (depend on territory).
        for model_name in (
            'shahtaj.dm.delivery',
            'shahtaj.visit',
            'shahtaj.visit.task',
            'shahtaj.visit.target',
            'shahtaj.weekly.schedule',
            'shahtaj.zone',
        ):
            if model_name not in self.env:
                continue
            Model = self.env[model_name].sudo().with_context(
                active_test=False,
                shahtaj_territory_cascade=True,
            )
            if 'company_id' in Model._fields:
                recs = Model.search([('company_id', '=', self.id)])
                if recs:
                    recs.unlink()

        # Shops / walk-ins for this company only (not the company partner).
        Partner = self.env['res.partner'].sudo().with_context(active_test=False)
        shops = Partner.search([
            ('company_id', '=', self.id),
            ('id', '!=', self.partner_id.id),
            '|',
            ('is_shahtaj_shop', '=', True),
            ('shahtaj_is_walk_in', '=', True),
        ])
        if shops:
            shops.unlink()

    def _shahtaj_clear_stock_defaults_for_company(self):
        """Drop ir.default rows that pin Production/Inventory locations to this company.

        Without this, unlinking stock.location fails with:
        "used as the default value of product.template.property_stock_production".
        """
        self.ensure_one()
        IrDefault = self.env['ir.default'].sudo()
        # All company-scoped defaults for this Dist tenant.
        IrDefault.search([('company_id', '=', self.id)]).unlink()

        # Also clear any default whose JSON value is one of this company's location ids
        # (covers odd cases where company_id on ir.default is empty).
        Location = self.env['stock.location'].sudo().with_context(active_test=False)
        locations = Location.search([('company_id', '=', self.id)])
        if not locations:
            return
        loc_json_values = {json.dumps(loc_id) for loc_id in locations.ids}
        loc_json_values |= {str(loc_id) for loc_id in locations.ids}
        field_names = (
            'property_stock_production',
            'property_stock_inventory',
        )
        field_ids = self.env['ir.model.fields'].sudo().search([
            ('model', '=', 'product.template'),
            ('name', 'in', field_names),
        ]).ids
        if field_ids:
            defaults = IrDefault.search([
                ('field_id', 'in', field_ids),
                ('json_value', 'in', list(loc_json_values)),
            ])
            defaults.unlink()

        # Clear company pointer to transit location before location unlink.
        if 'internal_transit_location_id' in self._fields and self.internal_transit_location_id:
            self.sudo().write({'internal_transit_location_id': False})

    def _shahtaj_delete_distributor_stock_accounting(self):
        """Remove stock + draft accounting artefacts for this company."""
        self.ensure_one()
        Move = self.env['account.move'].sudo().with_context(force_delete=True)
        posted = Move.search_count([
            ('company_id', '=', self.id),
            ('state', '=', 'posted'),
        ])
        if posted:
            raise UserError(_(
                'Cannot permanently delete "%(name)s": it has %(count)s posted '
                'journal entries. Archive it instead, or cancel/reverse those '
                'entries first.',
                name=self.display_name,
                count=posted,
            ))

        drafts = Move.search([
            ('company_id', '=', self.id),
            ('state', '!=', 'posted'),
        ])
        if drafts:
            drafts.button_cancel()
            drafts.unlink()

        # Sale orders / pickings for this company.
        if 'sale.order' in self.env:
            orders = self.env['sale.order'].sudo().search([('company_id', '=', self.id)])
            if orders:
                orders.unlink()
        if 'stock.picking' in self.env:
            pickings = self.env['stock.picking'].sudo().search([('company_id', '=', self.id)])
            if pickings:
                pickings.unlink()
        if 'stock.move' in self.env:
            moves = self.env['stock.move'].sudo().search([('company_id', '=', self.id)])
            if moves:
                moves._action_cancel()
                moves.unlink()
        if 'stock.quant' in self.env:
            quants = self.env['stock.quant'].sudo().search([('company_id', '=', self.id)])
            if quants:
                quants.with_context(force_unlink=True).unlink()

        # Must clear location defaults BEFORE warehouse/location unlink.
        self._shahtaj_clear_stock_defaults_for_company()

        if 'stock.warehouse' in self.env:
            warehouses = self.env['stock.warehouse'].sudo().with_context(
                active_test=False,
            ).search([('company_id', '=', self.id)])
            if warehouses:
                warehouses.unlink()
        if 'stock.location' in self.env:
            locations = self.env['stock.location'].sudo().with_context(
                active_test=False,
            ).search([('company_id', '=', self.id)])
            if locations:
                # Children first (deeper locations), then parents.
                locations.sorted(key=lambda loc: loc.parent_path or '', reverse=True).unlink()

        if 'ir.sequence' in self.env:
            seqs = self.env['ir.sequence'].sudo().search([('company_id', '=', self.id)])
            if seqs:
                seqs.unlink()

        # Clear partner AR/AP (set at create bootstrap) BEFORE journal/account unlink.
        self._shahtaj_clear_partner_account_properties()
        self._shahtaj_clear_company_accounting_pointers()

        Journal = self.env['account.journal'].sudo().with_context(active_test=False)
        journals = Journal.search([('company_id', '=', self.id)])
        if journals:
            # Payment method lines reference journals and block unlink.
            if 'account.payment.method.line' in self.env:
                lines = self.env['account.payment.method.line'].sudo().search([
                    ('journal_id', 'in', journals.ids),
                ])
                if lines:
                    lines.unlink()
            for journal in journals:
                vals = {}
                for fname in (
                    'default_account_id',
                    'suspense_account_id',
                    'profit_account_id',
                    'loss_account_id',
                    'bank_account_id',
                ):
                    if fname in journal._fields and journal[fname]:
                        vals[fname] = False
                if vals:
                    journal.write(vals)
            for journal in journals:
                try:
                    journal.unlink()
                except Exception as err:
                    raise UserError(_(
                        'Cannot permanently delete "%(name)s": journal "%(journal)s" '
                        'is still linked (%(err)s). Prefer Archive, or clear that '
                        'journal as Administrator first.',
                        name=self.display_name,
                        journal=journal.display_name,
                        err=err,
                    )) from err

        # Drop this company from multi-company accounts (Odoo 19 company_ids M2M).
        Account = self.env['account.account'].sudo().with_context(active_test=False)
        accounts = Account.search([('company_ids', 'in', self.id)])
        for account in accounts:
            remaining = account.company_ids.filtered(lambda c: c.id != self.id)
            if remaining:
                account.write({'company_ids': [(3, self.id)]})
            else:
                try:
                    account.unlink()
                except Exception:
                    # Last resort: leave orphan account inactive rather than block Dist delete.
                    if 'active' in account._fields:
                        account.write({'active': False})
                    account.write({'company_ids': [(3, self.id)]})

    def _shahtaj_clear_company_accounting_pointers(self):
        """Null company M2O fields that point at journals/accounts for this Dist.

        Otherwise journal/account unlink (or company unlink) fails with RESTRICT FKs.
        """
        self.ensure_one()
        vals = {}
        for fname in (
            'currency_exchange_journal_id',
            'automatic_entry_default_journal_id',
            'tax_cash_basis_journal_id',
            'account_opening_move_id',
            'account_journal_suspense_account_id',
            'account_journal_early_pay_discount_gain_account_id',
            'account_journal_early_pay_discount_loss_account_id',
            'account_default_pos_receivable_account_id',
            'account_cash_basis_base_account_id',
            'account_discount_income_allocation_id',
            'account_discount_expense_allocation_id',
            'income_account_id',
            'expense_account_id',
            'default_cash_difference_income_account_id',
            'default_cash_difference_expense_account_id',
            'transfer_account_id',
            'internal_transit_location_id',
        ):
            if fname in self._fields and self[fname]:
                vals[fname] = False
        if vals:
            self.sudo().write(vals)

    def _shahtaj_delete_distributor(self):
        """Permanently remove a distributor tenant and its company partner."""
        self.ensure_one()
        self._shahtaj_assert_distributor_tenant()
        company = self.sudo()
        partner = company.partner_id.sudo()
        company_name = company.name

        # 1) Deactivate then unlink Dist-home users (partners follow via user unlink rules).
        users = company._shahtaj_distributor_users()
        if users:
            # Move them off this company first so unlink does not block.
            fallback = self.env.ref('base.main_company', raise_if_not_found=False)
            other = self.env['res.company'].sudo().search(
                [('id', '!=', company.id)], limit=1, order='id',
            )
            home = fallback or other
            for user in users:
                user.write({
                    'active': False,
                    'company_id': home.id,
                    'company_ids': [(6, 0, [home.id])],
                })
            users.unlink()

        company._shahtaj_detach_company_from_all_users()
        company._shahtaj_delete_distributor_ops_data()
        company._shahtaj_delete_distributor_stock_accounting()

        self.env['shahtaj.activity.log'].sudo().log_business(
            operation='distributor.delete',
            name='Distributor company deleted',
            related_record=None,
            message=_('Deleted distributor %(company)s', company=company_name),
        )

        # Unlink company first (partner is RESTRICT from res_company.partner_id).
        company.unlink()
        # Company partner may remain; remove if unused.
        if partner.exists():
            other_companies = self.env['res.company'].sudo().search_count([
                ('partner_id', '=', partner.id),
            ])
            if not other_companies:
                try:
                    partner.unlink()
                except Exception:
                    partner.write({'active': False})
        return True

    def action_shahtaj_open_delete_distributor_wizard(self):
        """Open archive/delete wizard for Manufacturer on a distributor company."""
        self.ensure_one()
        if not (
            self.env.user.has_group('base.group_system')
            or self.env.user.has_group('shahtaj_oil.group_shahtaj_manufacturer')
        ):
            raise AccessError(_(
                'Only Manufacturer or Administrators can archive/delete distributors.'
            ))
        main = self._shahtaj_main_company()
        if main and self.id == main.id:
            raise UserError(_(
                'The main / HQ company cannot be archived or deleted as a distributor. '
                'Create a separate distributor company first, then remove that one.'
            ))
        if not self.shahtaj_is_distributor_company:
            # Broken Dist created mid-error: allow marking as Dist tenant (never HQ).
            self.sudo().write({'shahtaj_is_distributor_company': True})
        return {
            'type': 'ir.actions.act_window',
            'name': _('Archive / Delete Distributor'),
            'res_model': 'shahtaj.delete.distributor.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_company_id': self.id,
                'active_model': 'res.company',
                'active_id': self.id,
            },
        }

    @api.model
    def _shahtaj_fix_hq_distributor_flag(self):
        """HQ / main company must never be a removable distributor tenant."""
        main = self._shahtaj_main_company()
        if main and main.shahtaj_is_distributor_company:
            main.sudo().write({
                'shahtaj_is_distributor_company': False,
                'shahtaj_distributor_code': False,
            })

    @api.model
    def _shahtaj_backfill_company_ids(self):
        """Assign main company on Shahtaj ops rows / shops that still lack company_id.

        Does NOT mark the main company as a distributor tenant (HQ stays HQ).
        """
        main = self._shahtaj_main_company()
        if not main:
            return
        self._shahtaj_fix_hq_distributor_flag()

        Zone = self.env['shahtaj.zone'].sudo()
        zones = Zone.search([('company_id', '=', False)])
        if zones:
            zones.write({'company_id': main.id})

        Target = self.env['shahtaj.visit.target'].sudo()
        targets = Target.search([('company_id', '=', False)])
        if targets:
            targets.write({'company_id': main.id})

        Partner = self.env['res.partner'].sudo()
        shops = Partner.search([
            ('is_shahtaj_shop', '=', True),
            ('company_id', '=', False),
        ])
        for shop in shops:
            company = shop.zone_id.company_id
            if not company and shop.route_ids:
                company = shop.route_ids[:1].company_id
            if not company and shop.registered_by_id.company_id.shahtaj_is_distributor_company:
                company = shop.registered_by_id.company_id
            shop.write({'company_id': (company or main).id})
        walk_ins = Partner.search([
            ('shahtaj_is_walk_in', '=', True),
            ('company_id', '=', False),
        ])
        for walk_in in walk_ins:
            company = walk_in.create_uid.company_id
            if company and company.shahtaj_is_distributor_company:
                walk_in.write({'company_id': company.id})
            else:
                walk_in.write({'company_id': main.id})

        staff = self.env['res.users'].sudo().with_context(active_test=False).search([
            ('company_id.shahtaj_is_distributor_company', '=', True),
        ])
        for user in staff:
            partner = user.partner_id
            if partner and user.company_id and partner.company_id != user.company_id:
                partner.write({'company_id': user.company_id.id})

    @api.model
    def _shahtaj_run_setup_checks(self):
        """Called from data/shahtaj_user_access_sync.xml on every module upgrade."""
        from ..setup import run_all_setup_checks
        run_all_setup_checks(self.env)

    @api.model
    def _shahtaj_assert_manufacturer_portal(self):
        user = self.env.user
        if user.has_group('base.group_system') or user.has_group(
            'shahtaj_oil.group_shahtaj_manufacturer'
        ):
            return
        raise AccessError(_(
            'Only Manufacturer or Administrators can manage distributor companies.'
        ))

    @api.model
    def shahtaj_hq_portal_stats(self, ops_date=None):
        """HQ portal network stats (Manufacturer only).

        Dist counts + shared catalog, shops per Dist, and shop sale orders
        (field visits) for ops_date across all active Dist companies.
        """
        self._shahtaj_assert_manufacturer_portal()
        Company = self.sudo().with_context(active_test=False)
        Product = self.env['product.template'].sudo()
        Partner = self.env['res.partner'].sudo()
        SaleOrder = self.env['sale.order'].sudo()
        Users = self.env['res.users'].sudo()
        Portal = self.env['shahtaj.portal.read']

        dist_domain = self._shahtaj_removable_distributor_domain()
        active_dists = Company.search(
            dist_domain + [('active', '=', True)],
            order='name asc',
        )

        ops_date = (ops_date or '').strip() or Portal._pkt_today().isoformat()
        try:
            ops_start, ops_end = Portal._pkt_bounds(ops_date)
        except (TypeError, ValueError):
            ops_date = Portal._pkt_today().isoformat()
            ops_start, ops_end = Portal._pkt_bounds(ops_date)

        shops_by_distributor = []
        orders_by_distributor = []
        shops_total = 0
        orders_total = 0
        for company in active_dists:
            shop_count = Partner.search_count([
                ('is_shahtaj_shop', '=', True),
                ('active', '=', True),
                ('company_id', '=', company.id),
            ])
            shops_total += shop_count
            shops_by_distributor.append({
                'company_id': company.id,
                'name': company.name or '',
                'code': company.shahtaj_distributor_code or '',
                'shop_count': shop_count,
            })
            # Same definition as Dist overview: field-booked shop sale orders.
            order_count = SaleOrder.search_count([
                ('company_id', '=', company.id),
                ('shahtaj_visit_id', '!=', False),
                ('date_order', '>=', ops_start),
                ('date_order', '<=', ops_end),
            ])
            orders_total += order_count
            orders_by_distributor.append({
                'company_id': company.id,
                'name': company.name or '',
                'code': company.shahtaj_distributor_code or '',
                'order_count': order_count,
            })

        return {
            'distributor_active': Company.search_count(
                dist_domain + [('active', '=', True)]
            ),
            'distributor_archived': Company.search_count(
                dist_domain + [('active', '=', False)]
            ),
            'product_count': Product.search_count([
                ('sale_ok', '=', True),
                ('default_code', '!=', 'SHAHTAJ-LEGACY'),
            ]),
            'ops_date': ops_date,
            'shops_total': shops_total,
            'shops_by_distributor': shops_by_distributor,
            'orders_total': orders_total,
            'orders_by_distributor': orders_by_distributor,
            'field_worker_count': Users.search_count([
                '|',
                ('shahtaj_is_order_booker', '=', True),
                ('shahtaj_is_delivery_man', '=', True),
                ('company_id.shahtaj_is_distributor_company', '=', True),
                ('active', '=', True),
            ]),
            'field_booker_count': Users.search_count([
                ('shahtaj_is_order_booker', '=', True),
                ('company_id.shahtaj_is_distributor_company', '=', True),
                ('active', '=', True),
            ]),
            'field_dm_count': Users.search_count([
                ('shahtaj_is_delivery_man', '=', True),
                ('company_id.shahtaj_is_distributor_company', '=', True),
                ('active', '=', True),
            ]),
        }

    @api.model
    def shahtaj_hq_field_network(self):
        """HQ Field Network: Dist companies and their order bookers / delivery men."""
        self._shahtaj_assert_manufacturer_portal()
        Company = self.sudo().with_context(active_test=False)
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        companies = Company.search(
            self._shahtaj_removable_distributor_domain(),
            order='active desc, name asc',
        )
        workers = Users.search([
            '|',
            ('shahtaj_is_order_booker', '=', True),
            ('shahtaj_is_delivery_man', '=', True),
            ('company_id', 'in', companies.ids),
        ], order='name asc, id asc')
        workers.mapped('company_id')

        dist_rows = []
        for company in companies:
            company_workers = workers.filtered(lambda user: user.company_id.id == company.id)
            dist_rows.append({
                'id': company.id,
                'name': company.name or '',
                'code': company.shahtaj_distributor_code or '',
                'active': bool(company.active),
                'worker_count': len(company_workers),
                'booker_count': len(company_workers.filtered('shahtaj_is_order_booker')),
                'dm_count': len(company_workers.filtered('shahtaj_is_delivery_man')),
                'online_count': len(company_workers.filtered(
                    lambda user: user.active and user.shahtaj_online_status == 'online'
                )),
            })

        worker_rows = []
        for user in workers:
            company = user.company_id
            last_seen = user.shahtaj_last_seen_at
            worker_rows.append({
                'id': user.id,
                'name': user.name or '',
                'login': user.login or '',
                'employee_code': user.shahtaj_employee_code or '',
                'company_id': company.id if company else False,
                'company_name': company.name or '',
                'company_code': company.shahtaj_distributor_code or '',
                'role_key': 'order_booker' if user.shahtaj_is_order_booker else 'delivery_man',
                'role': 'Order Booker' if user.shahtaj_is_order_booker else 'Delivery Man',
                'active': bool(user.active),
                'status': user.shahtaj_online_status or 'offline',
                'last_seen_at': fields.Datetime.to_string(last_seen) if last_seen else '',
            })

        active_workers = [row for row in worker_rows if row['active']]
        return {
            'distributors': dist_rows,
            'workers': worker_rows,
            'totals': {
                'workers': len(active_workers),
                'bookers': len([row for row in active_workers if row['role_key'] == 'order_booker']),
                'delivery_men': len([row for row in active_workers if row['role_key'] == 'delivery_man']),
                'online': len([row for row in active_workers if row['status'] == 'online']),
            },
        }

    @api.model
    def shahtaj_hq_create_field_worker(self, vals):
        """Create an order booker or delivery man on one distributor company."""
        self._shahtaj_assert_manufacturer_portal()
        vals = vals or {}
        name = (vals.get('name') or '').strip()
        login = self.env['res.users']._shahtaj_normalize_login(vals.get('login'))
        password = vals.get('password') or ''
        role = (vals.get('role') or '').strip()
        employee_code = (vals.get('employee_code') or vals.get('shahtaj_employee_code') or '').strip()
        try:
            distributor_id = int(vals.get('distributor_id') or 0)
        except (TypeError, ValueError):
            distributor_id = 0

        if not name:
            raise UserError(_('Full name is required.'))
        if not login:
            raise UserError(_('Login is required.'))
        if not password:
            raise UserError(_('Password is required.'))
        if role not in ('order_booker', 'delivery_man'):
            raise UserError(_('Choose Order Booker or Delivery Man.'))
        if not distributor_id:
            raise UserError(_('Choose the distributor this field staff member belongs to.'))

        company = self.sudo().with_context(active_test=False).browse(distributor_id).exists()
        if not company or not company.shahtaj_is_distributor_company:
            raise UserError(_('Choose a valid distributor company.'))
        if not company.active:
            raise UserError(_('Cannot create field staff on an archived distributor.'))

        Users = self.env['res.users']
        if Users._shahtaj_login_conflict(login):
            raise UserError(_('Login "%s" is already used.', login))

        group_xmlid = (
            'shahtaj_oil.group_shahtaj_order_booker'
            if role == 'order_booker'
            else 'shahtaj_oil.group_shahtaj_delivery_man'
        )
        worker = Users.sudo().create({
            'name': name,
            'login': login,
            'password': password,
            'shahtaj_employee_code': employee_code or False,
            'company_id': company.id,
            'company_ids': [(6, 0, [company.id])],
            'group_ids': [(6, 0, [self.env.ref(group_xmlid).id])],
            'shahtaj_custom_frontend': False,
            'shahtaj_distributor_financial_access': False,
            'tz': 'Asia/Karachi',
            'country_id': self.env.ref('base.pk').id,
        })
        self.env['shahtaj.activity.log'].log_business(
            operation='hq.field_worker.create',
            name='Field staff created',
            related_record=worker,
            message=_(
                'Created %(role)s %(login)s for %(distributor)s',
                role='order booker' if role == 'order_booker' else 'delivery man',
                login=worker.login,
                distributor=company.name,
            ),
        )
        return {
            'id': worker.id,
            'name': worker.name,
            'login': worker.login,
            'company_id': company.id,
            'role': role,
        }

    @api.model
    def _shahtaj_hq_float(self, value, error_message):
        if value in (None, False, ''):
            return 0.0
        try:
            return float(value)
        except (TypeError, ValueError):
            raise UserError(error_message)

    @api.model
    def _shahtaj_hq_ops_date(self, ops_date=None):
        Portal = self.env['shahtaj.portal.read']
        ops_date = (ops_date or '').strip() or Portal._pkt_today().isoformat()
        try:
            start_dt, end_dt = Portal._pkt_bounds(ops_date)
        except (TypeError, ValueError):
            ops_date = Portal._pkt_today().isoformat()
            start_dt, end_dt = Portal._pkt_bounds(ops_date)
        return ops_date, start_dt, end_dt

    @api.model
    def _shahtaj_hq_dist_brief_rows(self, companies):
        return [{
            'id': company.id,
            'name': company.name or '',
            'code': company.shahtaj_distributor_code or '',
            'active': bool(company.active),
        } for company in companies]

    @api.model
    def shahtaj_hq_booker_performance(self, ops_date=None, company_id=None):
        """HQ booker performance for one Asia/Karachi day, grouped by Dist."""
        self._shahtaj_assert_manufacturer_portal()
        ops_date, start_dt, end_dt = self._shahtaj_hq_ops_date(ops_date)
        dists = self.sudo().with_context(active_test=False).search(
            self._shahtaj_removable_distributor_domain(),
            order='active desc, name asc',
        )
        if company_id:
            dists = dists.filtered(lambda company: company.id == int(company_id))
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        Task = self.env['shahtaj.visit.task'].sudo()
        SaleOrder = self.env['sale.order'].sudo()
        bookers = Users.search([
            ('shahtaj_is_order_booker', '=', True),
            ('company_id', 'in', dists.ids),
            ('active', '=', True),
        ], order='company_id, name, id')
        rows = []
        totals = {'bookers': 0, 'planned': 0, 'done': 0, 'pending': 0, 'orders': 0}
        for booker in bookers:
            company = booker.company_id
            tasks = Task.search([
                ('task_kind', '=', 'order_booker'),
                ('order_booker_id', '=', booker.id),
                ('scheduled_date', '=', ops_date),
                ('state', '!=', 'cancelled'),
            ])
            planned = len(tasks)
            done = len(tasks.filtered(lambda task: task.state == 'completed'))
            pending = len(tasks.filtered(lambda task: task.state in ('pending', 'in_progress')))
            skipped = len(tasks.filtered(lambda task: task.state == 'skipped'))
            orders = SaleOrder.search_count([
                ('company_id', '=', company.id),
                ('shahtaj_order_booker_id', '=', booker.id),
                ('shahtaj_visit_id', '!=', False),
                ('date_order', '>=', start_dt),
                ('date_order', '<=', end_dt),
            ])
            progress = round((done / planned) * 100.0, 1) if planned else 0.0
            rows.append({
                'id': booker.id,
                'name': booker.name or '',
                'login': booker.login or '',
                'employee_code': booker.shahtaj_employee_code or '',
                'company_id': company.id,
                'company_name': company.name or '',
                'company_code': company.shahtaj_distributor_code or '',
                'planned': planned,
                'done': done,
                'pending': pending,
                'skipped': skipped,
                'orders': orders,
                'progress': progress,
                'status': booker.shahtaj_online_status or 'offline',
            })
            totals['bookers'] += 1
            totals['planned'] += planned
            totals['done'] += done
            totals['pending'] += pending
            totals['orders'] += orders
        return {
            'date': ops_date,
            'distributors': self._shahtaj_hq_dist_brief_rows(dists),
            'rows': rows,
            'totals': totals,
        }

    @api.model
    def shahtaj_hq_booker_day_detail(self, booker_id, ops_date=None):
        """HQ drill-down: one booker's tasks and shop orders for a day."""
        self._shahtaj_assert_manufacturer_portal()
        ops_date, start_dt, end_dt = self._shahtaj_hq_ops_date(ops_date)
        booker = self.env['res.users'].sudo().with_context(active_test=False).browse(
            int(booker_id)
        ).exists()
        if not booker or not booker.shahtaj_is_order_booker:
            raise UserError(_('Order booker not found.'))
        if not booker.company_id.shahtaj_is_distributor_company:
            raise UserError(_('This order booker is not attributed to a distributor.'))
        tasks = self.env['shahtaj.visit.task'].sudo().search([
            ('task_kind', '=', 'order_booker'),
            ('order_booker_id', '=', booker.id),
            ('scheduled_date', '=', ops_date),
        ], order='route_id, shop_id, id')
        orders = self.env['sale.order'].sudo().search([
            ('company_id', '=', booker.company_id.id),
            ('shahtaj_order_booker_id', '=', booker.id),
            ('shahtaj_visit_id', '!=', False),
            ('date_order', '>=', start_dt),
            ('date_order', '<=', end_dt),
        ], order='date_order desc, id desc')
        return {
            'date': ops_date,
            'booker': {
                'id': booker.id,
                'name': booker.name or '',
                'login': booker.login or '',
                'employee_code': booker.shahtaj_employee_code or '',
                'company_id': booker.company_id.id,
                'company_name': booker.company_id.name or '',
                'company_code': booker.company_id.shahtaj_distributor_code or '',
            },
            'tasks': [{
                'id': task.id,
                'shop': task.shop_id.display_name or '',
                'route': task.route_id.display_name or '',
                'zone': task.zone_id.display_name or '',
                'state': task.state or '',
            } for task in tasks],
            'orders': [{
                'id': order.id,
                'name': order.name or '',
                'shop': order.partner_id.display_name or '',
                'amount': order.amount_untaxed or 0.0,
                'state': order.state or '',
            } for order in orders],
        }

    @api.model
    def shahtaj_hq_dm_performance(self, ops_date=None, company_id=None):
        """HQ delivery man performance for one Asia/Karachi day, grouped by Dist."""
        self._shahtaj_assert_manufacturer_portal()
        ops_date, _start_dt, _end_dt = self._shahtaj_hq_ops_date(ops_date)
        dists = self.sudo().with_context(active_test=False).search(
            self._shahtaj_removable_distributor_domain(),
            order='active desc, name asc',
        )
        if company_id:
            dists = dists.filtered(lambda company: company.id == int(company_id))
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        Delivery = self.env['shahtaj.dm.delivery'].sudo()
        dms = Users.search([
            ('shahtaj_is_delivery_man', '=', True),
            ('company_id', 'in', dists.ids),
            ('active', '=', True),
        ], order='company_id, name, id')
        done_states = ('delivered', 'returned')
        rows = []
        totals = {'delivery_men': 0, 'assigned': 0, 'done': 0, 'pending': 0}
        for dm in dms:
            company = dm.company_id
            jobs = Delivery.search([
                ('delivery_man_id', '=', dm.id),
                ('company_id', '=', company.id),
                ('scheduled_date', '=', ops_date),
            ])
            assigned = len(jobs)
            done = len(jobs.filtered(lambda job: job.state in done_states))
            pending = max(assigned - done, 0)
            progress = round((done / assigned) * 100.0, 1) if assigned else 0.0
            rows.append({
                'id': dm.id,
                'name': dm.name or '',
                'login': dm.login or '',
                'employee_code': dm.shahtaj_employee_code or '',
                'company_id': company.id,
                'company_name': company.name or '',
                'company_code': company.shahtaj_distributor_code or '',
                'assigned': assigned,
                'done': done,
                'pending': pending,
                'progress': progress,
                'status': dm.shahtaj_online_status or 'offline',
            })
            totals['delivery_men'] += 1
            totals['assigned'] += assigned
            totals['done'] += done
            totals['pending'] += pending
        return {
            'date': ops_date,
            'distributors': self._shahtaj_hq_dist_brief_rows(dists),
            'rows': rows,
            'totals': totals,
        }

    @api.model
    def shahtaj_hq_dm_day_detail(self, dm_id, ops_date=None):
        """HQ drill-down: one delivery man's jobs for a day."""
        self._shahtaj_assert_manufacturer_portal()
        ops_date, _start_dt, _end_dt = self._shahtaj_hq_ops_date(ops_date)
        dm = self.env['res.users'].sudo().with_context(active_test=False).browse(
            int(dm_id)
        ).exists()
        if not dm or not dm.shahtaj_is_delivery_man:
            raise UserError(_('Delivery man not found.'))
        if not dm.company_id.shahtaj_is_distributor_company:
            raise UserError(_('This delivery man is not attributed to a distributor.'))
        jobs = self.env['shahtaj.dm.delivery'].sudo().search([
            ('delivery_man_id', '=', dm.id),
            ('company_id', '=', dm.company_id.id),
            ('scheduled_date', '=', ops_date),
        ], order='id desc')
        return {
            'date': ops_date,
            'delivery_man': {
                'id': dm.id,
                'name': dm.name or '',
                'login': dm.login or '',
                'employee_code': dm.shahtaj_employee_code or '',
                'company_id': dm.company_id.id,
                'company_name': dm.company_id.name or '',
                'company_code': dm.company_id.shahtaj_distributor_code or '',
            },
            'jobs': [{
                'id': job.id,
                'order': job.sale_order_id.display_name or '',
                'shop': job.partner_id.display_name or '',
                'state': job.state or '',
                'field_state': job.field_state or '',
            } for job in jobs],
        }

    @api.model
    def _shahtaj_hq_target_row(self, target):
        company = target.company_id
        booker = target.order_booker_id
        return {
            'id': target.id,
            'name': target.name or '',
            'company_id': company.id if company else False,
            'company_name': company.name or '',
            'company_code': company.shahtaj_distributor_code or '',
            'booker_id': booker.id if booker else False,
            'booker_name': booker.name or '',
            'date_start': fields.Date.to_string(target.date_start) if target.date_start else '',
            'date_end': fields.Date.to_string(target.date_end) if target.date_end else '',
            'period_status': target.period_status or '',
            'target_type': target.target_type or '',
            'target_value': target.target_value or 0.0,
            'target_weight_uom': target.target_weight_uom or 'kg',
            'achieved_value': target.achieved_value or 0.0,
            'remaining_value': target.remaining_value or 0.0,
            'progress_percent': target.progress_percent or 0.0,
            'sales_value': target.sales_value or 0.0,
            'active': bool(target.active),
            'lines': [{
                'id': line.id,
                'product_id': line.product_id.id,
                'product_name': line.product_id.display_name or '',
                'measure_type': line.measure_type or 'qty',
                'target_value': line.target_value or 0.0,
                'target_weight_uom': line.target_weight_uom or 'kg',
                'achieved_value': line.achieved_value or 0.0,
                'progress_percent': line.progress_percent or 0.0,
            } for line in target.line_ids],
        }

    @api.model
    def shahtaj_hq_field_targets(self, company_id=None):
        """HQ list of Dist order booker targets, plus bookers and catalog products."""
        self._shahtaj_assert_manufacturer_portal()
        dists = self.sudo().with_context(active_test=False).search(
            self._shahtaj_removable_distributor_domain(),
            order='active desc, name asc',
        )
        if company_id:
            dists = dists.filtered(lambda company: company.id == int(company_id))
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        bookers = Users.search([
            ('shahtaj_is_order_booker', '=', True),
            ('company_id', 'in', dists.ids),
            ('active', '=', True),
        ], order='company_id, name, id')
        targets = self.env['shahtaj.visit.target'].sudo().with_context(active_test=False).search([
            ('company_id', 'in', dists.ids),
        ], order='date_start desc, id desc')
        products = self.env['product.product'].sudo().search([
            ('sale_ok', '=', True),
            ('active', '=', True),
            ('product_tmpl_id.active', '=', True),
            ('default_code', '!=', 'SHAHTAJ-LEGACY'),
        ], order='name asc')
        return {
            'distributors': self._shahtaj_hq_dist_brief_rows(dists),
            'bookers': [{
                'id': booker.id,
                'name': booker.name or '',
                'company_id': booker.company_id.id,
                'company_name': booker.company_id.name or '',
            } for booker in bookers],
            'products': [{
                'id': product.id,
                'name': product.display_name or product.name or '',
            } for product in products],
            'targets': [self._shahtaj_hq_target_row(target) for target in targets],
        }

    @api.model
    def shahtaj_hq_save_field_target(self, vals):
        """Create or update a Dist booker target from HQ."""
        self._shahtaj_assert_manufacturer_portal()
        vals = vals or {}
        try:
            booker_id = int(vals.get('booker_id') or vals.get('order_booker_id') or 0)
        except (TypeError, ValueError):
            booker_id = 0
        booker = self.env['res.users'].sudo().with_context(active_test=False).browse(booker_id).exists()
        if not booker or not booker.shahtaj_is_order_booker:
            raise UserError(_('Choose an order booker.'))
        company = booker.company_id
        if not company or not company.shahtaj_is_distributor_company:
            raise UserError(_('The order booker must belong to a distributor.'))
        target_type = (vals.get('target_type') or '').strip()
        date_start = vals.get('date_start') or ''
        date_end = vals.get('date_end') or ''
        if not date_start or not date_end or not target_type:
            raise UserError(_('Start date, end date, and target type are required.'))
        lines = vals.get('lines') or []
        payload = {
            'company_id': company.id,
            'order_booker_id': booker.id,
            'date_start': date_start,
            'date_end': date_end,
            'target_type': target_type,
            'active': bool(vals.get('active', True)),
            'product_id': False,
            'target_weight_uom': vals.get('target_weight_uom') or 'kg',
        }
        if target_type == 'product_bundle':
            payload['target_value'] = 100.0
        else:
            payload['target_value'] = self._shahtaj_hq_float(
                vals.get('target_value'),
                _('Enter a valid target value.'),
            )
        line_commands = [(5, 0, 0)]
        for line in lines:
            try:
                product_id = int(line.get('product_id') or 0)
            except (TypeError, ValueError):
                product_id = 0
            if not product_id:
                continue
            line_commands.append((0, 0, {
                'product_id': product_id,
                'measure_type': (
                    line.get('measure_type') or 'qty'
                    if target_type == 'product_bundle'
                    else ('weight' if target_type == 'collective_weight' else 'qty')
                ),
                'target_value': (
                    self._shahtaj_hq_float(
                        line.get('target_value'),
                        _('Enter a valid product target value.'),
                    )
                    if target_type == 'product_bundle' else 0.0
                ),
                'target_weight_uom': line.get('target_weight_uom') or payload['target_weight_uom'] or 'kg',
            }))
        payload['line_ids'] = line_commands
        Target = self.env['shahtaj.visit.target'].sudo().with_company(company)
        try:
            target_id = int(vals.get('id') or 0)
        except (TypeError, ValueError):
            target_id = 0
        try:
            if target_id:
                target = Target.with_context(active_test=False).browse(target_id).exists()
                if not target:
                    raise UserError(_('Target not found.'))
                if not target.company_id.shahtaj_is_distributor_company:
                    raise UserError(_('This target is not attributed to a distributor.'))
                if booker.id != target.order_booker_id.id or company.id != target.company_id.id:
                    raise UserError(_(
                        'Distributor and order booker cannot be changed on an existing target. '
                        'Update the target criteria only.'
                    ))
                payload['order_booker_id'] = target.order_booker_id.id
                payload['company_id'] = target.company_id.id
                target.write(payload)
            else:
                target = Target.create(payload)
        except ValidationError as err:
            raise UserError(err.args[0] if err.args else str(err)) from err
        return self._shahtaj_hq_target_row(target)

    @api.model
    def shahtaj_hq_set_field_target_active(self, target_id, active):
        """Archive or restore a Dist booker target from HQ."""
        self._shahtaj_assert_manufacturer_portal()
        target = self.env['shahtaj.visit.target'].sudo().with_context(active_test=False).browse(
            int(target_id)
        ).exists()
        if not target:
            raise UserError(_('Target not found.'))
        if not target.company_id.shahtaj_is_distributor_company:
            raise UserError(_('This target is not attributed to a distributor.'))
        target.write({'active': bool(active)})
        return True

    @api.model
    def _shahtaj_hq_active_dist_companies(self, company_id=None):
        """Active Dist companies for HQ analytics (optional single Dist filter)."""
        Company = self.sudo().with_context(active_test=False)
        domain = self._shahtaj_removable_distributor_domain() + [('active', '=', True)]
        if company_id:
            domain.append(('id', '=', int(company_id)))
        return Company.search(domain, order='name asc')

    @api.model
    def _shahtaj_hq_report_parse_range(self, date_from=None, date_to=None):
        """Default last 6 calendar months (PKT today). Returns date + UTC datetime bounds."""
        Portal = self.env['shahtaj.portal.read']
        today = Portal._pkt_today()
        try:
            end = datetime.strptime((date_to or '').strip(), '%Y-%m-%d').date()
        except (TypeError, ValueError):
            end = today
        try:
            start = datetime.strptime((date_from or '').strip(), '%Y-%m-%d').date()
        except (TypeError, ValueError):
            start = (end.replace(day=1) - timedelta(days=150)).replace(day=1)
        if start > end:
            start, end = end, start
        # Cap to 24 months to keep charts readable.
        if (end - start).days > 750:
            start = end - timedelta(days=750)
        span_days = (end - start).days + 1
        bucket = 'day' if span_days <= 62 else 'month'
        start_dt, _ = Portal._pkt_bounds(start.isoformat())
        _, end_dt = Portal._pkt_bounds(end.isoformat())
        return start, end, start_dt, end_dt, bucket

    @api.model
    def _shahtaj_hq_bucket_keys(self, start, end, bucket):
        keys = []
        if bucket == 'day':
            cur = start
            while cur <= end:
                keys.append(cur.isoformat())
                cur += timedelta(days=1)
            return keys
        cur = start.replace(day=1)
        end_month = end.replace(day=1)
        while cur <= end_month:
            keys.append(cur.strftime('%Y-%m'))
            if cur.month == 12:
                cur = cur.replace(year=cur.year + 1, month=1)
            else:
                cur = cur.replace(month=cur.month + 1)
        return keys

    @api.model
    def _shahtaj_hq_pkt_bucket(self, dt_value, bucket):
        """Map stored UTC datetime to PKT day/month bucket key."""
        if not dt_value:
            return False
        if isinstance(dt_value, str):
            dt_value = fields.Datetime.from_string(dt_value)
        pkt = dt_value + timedelta(hours=5)
        if bucket == 'day':
            return pkt.date().isoformat()
        return pkt.strftime('%Y-%m')

    @api.model
    def _shahtaj_hq_label_for_key(self, key, bucket):
        if bucket == 'day':
            try:
                day = datetime.strptime(key, '%Y-%m-%d')
                return day.strftime('%d %b')
            except ValueError:
                return key
        try:
            month = datetime.strptime(key + '-01', '%Y-%m-%d')
            return month.strftime('%b %Y')
        except ValueError:
            return key

    @api.model
    def shahtaj_hq_report_meta(self):
        """Filter options for HQ network reports (Manufacturer only)."""
        self._shahtaj_assert_manufacturer_portal()
        dists = self._shahtaj_hq_active_dist_companies()
        products = self.env['product.product'].sudo().search([
            ('sale_ok', '=', True),
            ('default_code', '!=', 'SHAHTAJ-LEGACY'),
            ('active', '=', True),
        ], order='name asc', limit=500)
        Portal = self.env['shahtaj.portal.read']
        today = Portal._pkt_today()
        default_from = (today.replace(day=1) - timedelta(days=150)).replace(day=1)
        return {
            'distributors': [
                {
                    'id': c.id,
                    'name': c.name or '',
                    'code': c.shahtaj_distributor_code or '',
                }
                for c in dists
            ],
            'products': [
                {
                    'id': p.id,
                    'name': p.display_name or p.name or '',
                }
                for p in products
            ],
            'default_date_from': default_from.isoformat(),
            'default_date_to': today.isoformat(),
        }

    @api.model
    def shahtaj_hq_report_series(
        self,
        report_type='orders',
        date_from=None,
        date_to=None,
        company_id=None,
        product_id=None,
        shop_mode='registered',
    ):
        """HQ network time-series for Reports charts (Manufacturer only).

        report_type: orders | shops | deliveries | visits | products
        shop_mode: registered (new in bucket) | total (cumulative)
        Counts use the same business definitions as Dist overview where possible.
        """
        self._shahtaj_assert_manufacturer_portal()
        report_type = (report_type or 'orders').strip()
        if report_type not in ('orders', 'shops', 'deliveries', 'visits', 'products'):
            raise UserError(_('Unknown HQ report type.'))

        dists = self._shahtaj_hq_active_dist_companies(company_id)
        company_ids = dists.ids
        start, end, start_dt, end_dt, bucket = self._shahtaj_hq_report_parse_range(
            date_from, date_to,
        )
        keys = self._shahtaj_hq_bucket_keys(start, end, bucket)
        labels = [self._shahtaj_hq_label_for_key(k, bucket) for k in keys]
        empty = {
            'report_type': report_type,
            'bucket': bucket,
            'date_from': start.isoformat(),
            'date_to': end.isoformat(),
            'labels': labels,
            'datasets': [],
            'total': 0,
            'unit': 'count',
        }
        if not company_ids and report_type != 'products':
            return empty
        # Products can still run with Dist filter empty → no demand lines.
        if not company_ids and report_type == 'products':
            return empty

        range_meta = {
            'date_from': start.isoformat(),
            'date_to': end.isoformat(),
        }
        if report_type == 'orders':
            payload = self._shahtaj_hq_series_orders(
                company_ids, start_dt, end_dt, keys, labels, bucket, dists,
            )
        elif report_type == 'shops':
            payload = self._shahtaj_hq_series_shops(
                company_ids, start_dt, end_dt, keys, labels, bucket,
                shop_mode or 'registered',
            )
        elif report_type == 'deliveries':
            payload = self._shahtaj_hq_series_deliveries(
                company_ids, start, end, keys, labels, bucket,
            )
        elif report_type == 'visits':
            payload = self._shahtaj_hq_series_visits(
                company_ids, start_dt, end_dt, keys, labels, bucket,
            )
        else:
            payload = self._shahtaj_hq_series_products(
                company_ids, start_dt, end_dt, keys, labels, bucket, product_id,
            )
        payload.update(range_meta)
        return payload

    @api.model
    def _shahtaj_hq_fill_series(self, keys, counts_by_key):
        return [int(counts_by_key.get(k, 0) or 0) for k in keys]

    @api.model
    def _shahtaj_hq_series_orders(self, company_ids, start_dt, end_dt, keys, labels, bucket, dists):
        SaleOrder = self.env['sale.order'].sudo()
        domain = [
            ('company_id', 'in', company_ids),
            ('shahtaj_visit_id', '!=', False),
            ('date_order', '>=', start_dt),
            ('date_order', '<=', end_dt),
        ]
        # Collective: one series. Single Dist filter already applied via company_ids.
        rows = SaleOrder.search_read(domain, ['date_order', 'company_id'], order='date_order asc')
        key_set = set(keys)
        counts = defaultdict(int)
        for row in rows:
            key = self._shahtaj_hq_pkt_bucket(row.get('date_order'), bucket)
            if key and key in key_set:
                counts[key] += 1
        data = self._shahtaj_hq_fill_series(keys, counts)
        label = 'All distributors'
        if len(company_ids) == 1 and dists:
            label = dists[0].name or 'Distributor'
        return {
            'report_type': 'orders',
            'bucket': bucket,
            'labels': labels,
            'datasets': [{'id': 'orders', 'label': label, 'data': data}],
            'total': sum(data),
            'unit': 'orders',
        }

    @api.model
    def _shahtaj_hq_series_shops(self, company_ids, start_dt, end_dt, keys, labels, bucket, shop_mode):
        Partner = self.env['res.partner'].sudo()
        domain = [
            ('is_shahtaj_shop', '=', True),
            ('company_id', 'in', company_ids),
            ('create_date', '>=', start_dt),
            ('create_date', '<=', end_dt),
        ]
        rows = Partner.with_context(active_test=False).search_read(
            domain, ['create_date'], order='create_date asc',
        )
        key_set = set(keys)
        counts = defaultdict(int)
        for row in rows:
            key = self._shahtaj_hq_pkt_bucket(row.get('create_date'), bucket)
            if key and key in key_set:
                counts[key] += 1
        registered = self._shahtaj_hq_fill_series(keys, counts)
        if (shop_mode or 'registered') == 'total':
            # Shops already existing before range start.
            prior = Partner.with_context(active_test=False).search_count([
                ('is_shahtaj_shop', '=', True),
                ('company_id', 'in', company_ids),
                ('create_date', '<', start_dt),
            ])
            running = prior
            data = []
            for n in registered:
                running += n
                data.append(running)
            series_label = 'Total shops'
            total = data[-1] if data else prior
        else:
            data = registered
            series_label = 'Shops registered'
            total = sum(data)
        return {
            'report_type': 'shops',
            'bucket': bucket,
            'date_from': '',
            'date_to': '',
            'labels': labels,
            'datasets': [{'id': 'shops', 'label': series_label, 'data': data}],
            'total': total,
            'unit': 'shops',
            'shop_mode': shop_mode or 'registered',
        }

    @api.model
    def _shahtaj_hq_series_deliveries(self, company_ids, start, end, keys, labels, bucket):
        # Dist overview uses scheduled_date (date field) for DM jobs.
        Delivery = self.env['shahtaj.dm.delivery'].sudo()
        domain = [
            ('company_id', 'in', company_ids),
            ('scheduled_date', '>=', start.isoformat()),
            ('scheduled_date', '<=', end.isoformat()),
            ('state', '!=', 'not_ready'),
        ]
        rows = Delivery.search_read(domain, ['scheduled_date'], order='scheduled_date asc')
        counts = defaultdict(int)
        for row in rows:
            sched = row.get('scheduled_date')
            if not sched:
                continue
            if bucket == 'day':
                key = str(sched)
            else:
                key = str(sched)[:7]
            counts[key] += 1
        data = self._shahtaj_hq_fill_series(keys, counts)
        return {
            'report_type': 'deliveries',
            'bucket': bucket,
            'date_from': '',
            'date_to': '',
            'labels': labels,
            'datasets': [{'id': 'deliveries', 'label': 'Delivery jobs', 'data': data}],
            'total': sum(data),
            'unit': 'jobs',
        }

    @api.model
    def _shahtaj_hq_series_visits(self, company_ids, start_dt, end_dt, keys, labels, bucket):
        Visit = self.env['shahtaj.visit'].sudo()
        domain = [
            ('company_id', 'in', company_ids),
            ('started_at', '>=', start_dt),
            ('started_at', '<=', end_dt),
        ]
        rows = Visit.search_read(domain, ['started_at'], order='started_at asc')
        key_set = set(keys)
        counts = defaultdict(int)
        for row in rows:
            key = self._shahtaj_hq_pkt_bucket(row.get('started_at'), bucket)
            if key and key in key_set:
                counts[key] += 1
        data = self._shahtaj_hq_fill_series(keys, counts)
        return {
            'report_type': 'visits',
            'bucket': bucket,
            'date_from': '',
            'date_to': '',
            'labels': labels,
            'datasets': [{'id': 'visits', 'label': 'Shop visits', 'data': data}],
            'total': sum(data),
            'unit': 'visits',
        }

    @api.model
    def _shahtaj_hq_series_products(self, company_ids, start_dt, end_dt, keys, labels, bucket, product_id):
        Line = self.env['sale.order.line'].sudo()
        domain = [
            ('order_id.company_id', 'in', company_ids),
            ('order_id.shahtaj_visit_id', '!=', False),
            ('order_id.date_order', '>=', start_dt),
            ('order_id.date_order', '<=', end_dt),
            ('product_id', '!=', False),
        ]
        if product_id:
            domain.append(('product_id', '=', int(product_id)))
        rows = Line.search_read(
            domain,
            ['product_id', 'product_uom_qty', 'order_id'],
        )
        if not rows:
            return {
                'report_type': 'products',
                'bucket': bucket,
                'date_from': '',
                'date_to': '',
                'labels': labels,
                'datasets': [],
                'total': 0,
                'unit': 'qty',
            }
        order_ids = list({r['order_id'][0] for r in rows if r.get('order_id')})
        orders = {
            o.id: o.date_order
            for o in self.env['sale.order'].sudo().browse(order_ids)
        }
        # product_id -> bucket -> qty
        by_product = defaultdict(lambda: defaultdict(float))
        totals = defaultdict(float)
        for row in rows:
            pid = row['product_id'][0] if row.get('product_id') else False
            if not pid:
                continue
            oid = row['order_id'][0] if row.get('order_id') else False
            key = self._shahtaj_hq_pkt_bucket(orders.get(oid), bucket)
            if not key:
                continue
            qty = float(row.get('product_uom_qty') or 0.0)
            by_product[pid][key] += qty
            totals[pid] += qty

        if product_id:
            selected = [int(product_id)]
        else:
            # Top products by demand — keeps multi-line charts readable.
            selected = [
                pid for pid, _qty in sorted(
                    totals.items(), key=lambda item: item[1], reverse=True,
                )[:8]
            ]

        Product = self.env['product.product'].sudo()
        names = {
            p.id: (p.display_name or p.name or str(p.id))
            for p in Product.browse(selected)
        }
        datasets = []
        grand = 0.0
        for pid in selected:
            data = [
                float_round(by_product[pid].get(k, 0.0), precision_digits=2)
                for k in keys
            ]
            grand += sum(data)
            datasets.append({
                'id': f'product_{pid}',
                'label': names.get(pid, str(pid)),
                'data': data,
            })
        # Fix date_from/date_to in orders series - I'll fix orders return dates properly below
        return {
            'report_type': 'products',
            'bucket': bucket,
            'date_from': '',
            'date_to': '',
            'labels': labels,
            'datasets': datasets,
            'total': float_round(grand, precision_digits=2),
            'unit': 'qty',
        }

    @api.model
    def shahtaj_hq_list_distributors(self):
        """HQ portal: list Dist companies including archived."""
        self._shahtaj_assert_manufacturer_portal()
        companies = self.sudo().with_context(active_test=False).search(
            self._shahtaj_removable_distributor_domain(),
            order='active desc, name asc',
        )
        rows = []
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        for company in companies:
            admin = Users.search([
                ('company_id', '=', company.id),
                ('shahtaj_is_distributor', '=', True),
            ], limit=1, order='id asc')
            rows.append({
                'id': company.id,
                'name': company.name or '',
                'code': company.shahtaj_distributor_code or '',
                'phone': company.phone or '',
                'email': company.email or '',
                'active': bool(company.active),
                'admin_login': admin.login if admin else '',
                'admin_name': admin.name if admin else '',
            })
        return rows

    @api.model
    def shahtaj_hq_create_distributor(self, vals):
        """HQ portal: create Dist via existing wizard (same ACL / bootstrap)."""
        self._shahtaj_assert_manufacturer_portal()
        vals = vals or {}
        wizard = self.env['shahtaj.create.distributor.wizard'].create({
            'name': (vals.get('name') or '').strip(),
            'code': (vals.get('code') or '').strip() or False,
            'phone': (vals.get('phone') or '').strip() or False,
            'email': (vals.get('email') or '').strip() or False,
            'admin_name': (vals.get('admin_name') or '').strip(),
            'admin_login': (vals.get('admin_login') or '').strip(),
            'admin_password': vals.get('admin_password') or '',
            'use_custom_frontend': bool(vals.get('use_custom_frontend', True)),
        })
        wizard.action_create_distributor()
        company = self.sudo().search([
            ('shahtaj_is_distributor_company', '=', True),
            ('name', '=', wizard.name),
        ], order='id desc', limit=1)
        return {
            'ok': True,
            'company_id': company.id if company else False,
            'company_name': wizard.name,
            'admin_login': wizard.admin_login,
        }

    @api.model
    def shahtaj_hq_manage_distributor(self, company_id, mode='archive'):
        """HQ portal: archive or permanently delete a Dist company."""
        self._shahtaj_assert_manufacturer_portal()
        if mode not in ('archive', 'delete', 'restore'):
            raise UserError(_('Invalid action. Use archive, restore, or delete.'))
        company = self.sudo().with_context(active_test=False).browse(int(company_id))
        if not company.exists():
            raise UserError(_('Distributor company not found.'))
        if mode == 'restore':
            name = company.name
            company._shahtaj_restore_distributor()
            return {
                'ok': True,
                'mode': mode,
                'company_name': name,
                'warning': '',
            }
        wizard = self.env['shahtaj.delete.distributor.wizard'].with_context(
            active_model='res.company',
            active_id=int(company_id),
        ).create({
            'company_id': int(company_id),
            'mode': mode,
        })
        name = wizard.company_name or wizard.company_id.name
        warning = wizard.warning_message or ''
        wizard.action_confirm()
        return {
            'ok': True,
            'mode': mode,
            'company_name': name,
            'warning': warning,
        }

    @api.model
    def shahtaj_hq_distributor_impact(self, company_id):
        """HQ portal: preview archive/delete impact for confirm UI."""
        self._shahtaj_assert_manufacturer_portal()
        wizard = self.env['shahtaj.delete.distributor.wizard'].with_context(
            active_model='res.company',
            active_id=int(company_id),
            active_test=False,
        ).create({
            'company_id': int(company_id),
            'mode': 'archive',
        })
        return {
            'company_id': wizard.company_id.id,
            'company_name': wizard.company_name or '',
            'posted_move_count': wizard.posted_move_count,
            'user_count': wizard.user_count,
            'zone_count': wizard.zone_count,
            'shop_count': wizard.shop_count,
            'warning_message': wizard.warning_message or '',
        }

    @api.model
    def shahtaj_get_app_info(self):
        """Installed Shahtaj Oil module version for the portal settings tab."""
        Module = self.env['ir.module.module']
        info = Module.get_module_info('shahtaj_oil') or {}
        module = Module.sudo().search([('name', '=', 'shahtaj_oil')], limit=1)
        version = (
            info.get('version')
            or module.installed_version
            or module.latest_version
            or ''
        )
        return {
            'name': info.get('name') or module.shortdesc or 'Shahtaj Oil',
            'version': version,
        }

    @api.model
    def _shahtaj_can_edit_brand_profile(self):
        """Network brand (Amna Foods) — Manufacturer / HQ or Settings Admin only."""
        user = self.env.user
        return (
            user.has_group('base.group_system')
            or user.has_group('shahtaj_oil.group_shahtaj_manufacturer')
        )

    @api.model
    def _shahtaj_broadcast_hq_logo(self, logo):
        """Copy HQ logo onto every Dist company (branding only; names stay Dist-local)."""
        dists = self.sudo().search([
            ('shahtaj_is_distributor_company', '=', True),
        ])
        if dists:
            dists.write({'logo': logo or False})

    @api.model
    def shahtaj_get_company_profile(self):
        """Portal: HQ brand name, phone, and logo (readable by every Dist via sudo HQ)."""
        company = self._shahtaj_main_company()
        if not company:
            return {
                'id': False,
                'name': '',
                'phone': '',
                'logo': False,
            }
        logo = company.logo or False
        if logo and isinstance(logo, bytes):
            logo = logo.decode()
        return {
            'id': company.id,
            'name': company.name or '',
            'phone': company.phone or '',
            'logo': logo,
        }

    @api.model
    def shahtaj_set_company_profile(self, name=None, phone=None, logo=None):
        """HQ-only: save network brand on main company; broadcast logo to all Dist."""
        if not self._shahtaj_can_edit_brand_profile():
            raise AccessError(_(
                'Only Manufacturer / HQ can change the network company profile and logo.'
            ))
        company = self._shahtaj_main_company()
        if not company:
            raise UserError(_('Headquarters company was not found.'))
        vals = {}
        if name is not None:
            clean_name = (name or '').strip()
            if not clean_name:
                raise ValidationError(_('Company name is required.'))
            vals['name'] = clean_name
        if phone is not None:
            vals['phone'] = (phone or '').strip() or False
        if logo is not None:
            vals['logo'] = logo or False
        if vals:
            company.write(vals)
            if 'logo' in vals:
                self._shahtaj_broadcast_hq_logo(vals['logo'])
            self.env['shahtaj.activity.log'].log_business(
                operation='settings.hq_brand_profile',
                name='HQ brand profile updated',
                related_record=company,
                message=_('Network brand updated on Headquarters.'),
            )
        return self.shahtaj_get_company_profile()
