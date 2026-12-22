# -*- coding: utf-8 -*-
"""HQ owns tax definitions. Each Dist gets a usable company copy."""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError


class AccountTax(models.Model):
    _inherit = 'account.tax'

    shahtaj_source_tax_id = fields.Many2one(
        'account.tax',
        string='HQ Source Tax',
        copy=False,
        index=True,
        ondelete='restrict',
        help='HQ tax this distributor copy was created from.',
    )

    def _shahtaj_user_can_manage_tax_master(self):
        user = self.env.user
        return bool(
            self.env.su
            or user.has_group('base.group_system')
            or user.has_group('shahtaj_oil.group_shahtaj_manufacturer')
        )

    def _shahtaj_assert_can_manage_tax_master(self):
        if self._shahtaj_user_can_manage_tax_master():
            return
        raise AccessError(_(
            'Only HQ can create or change tax definitions. '
            'Distributors can still change taxes on orders and invoices.'
        ))

    def _shahtaj_is_syncing_taxes(self):
        return bool(self.env.context.get('shahtaj_syncing_distributor_taxes'))

    def _shahtaj_company_from_vals(self, vals):
        company_id = vals.get('company_id') or self.env.company.id
        return self.env['res.company'].sudo().browse(company_id)

    def _shahtaj_country_id_from_vals(self, vals, company):
        if vals.get('country_id'):
            return vals['country_id']
        country = company.account_fiscal_country_id or company.partner_id.country_id
        return country.id if country else False

    def _shahtaj_tax_group_matches(self, group, company, country_id):
        if not group or group.company_id != company:
            return False
        if country_id and group.country_id and group.country_id.id != country_id:
            return False
        return True

    def _shahtaj_prepare_tax_vals(self, vals, force_hq=False):
        """Fill company, country, and tax group so Odoo 19 can save the tax."""
        vals = dict(vals)
        if force_hq:
            hq = self.env['res.company']._shahtaj_main_company()
            if hq:
                vals['company_id'] = hq.id
        company = self._shahtaj_company_from_vals(vals)
        if not company:
            return vals
        country_id = self._shahtaj_country_id_from_vals(vals, company)
        if country_id and not vals.get('country_id'):
            vals['country_id'] = country_id
        current_group = self.env['account.tax.group']
        if vals.get('tax_group_id'):
            current_group = self.env['account.tax.group'].sudo().browse(
                vals['tax_group_id']
            )
        if not self._shahtaj_tax_group_matches(current_group, company, country_id):
            group = company._shahtaj_ensure_tax_group()
            if group:
                vals['tax_group_id'] = group.id
        return vals

    @api.depends('company_id', 'country_id')
    def _compute_tax_group_id(self):
        super()._compute_tax_group_id()
        for tax in self:
            if tax.tax_group_id or not tax.company_id:
                continue
            group = tax.company_id.sudo()._shahtaj_ensure_tax_group()
            if group:
                tax.tax_group_id = group

    @api.model_create_multi
    def create(self, vals_list):
        syncing = self._shahtaj_is_syncing_taxes()
        if not syncing:
            self._shahtaj_assert_can_manage_tax_master()
        vals_list = [
            self._shahtaj_prepare_tax_vals(vals, force_hq=not syncing)
            for vals in vals_list
        ]
        taxes = super().create(vals_list)
        if not syncing:
            taxes._shahtaj_sync_copies_and_products()
        return taxes

    def write(self, vals):
        if not self._shahtaj_is_syncing_taxes() and not self.env.su:
            self._shahtaj_assert_can_manage_tax_master()
            if self.filtered('shahtaj_source_tax_id'):
                raise AccessError(_(
                    'Distributor tax copies are maintained by HQ. '
                    'Change the HQ tax instead.'
                ))
        res = super().write(vals)
        missing = self.filtered(lambda tax: not tax.tax_group_id and tax.company_id)
        for tax in missing:
            group = tax.company_id.sudo()._shahtaj_ensure_tax_group()
            if group:
                super(AccountTax, tax).write({'tax_group_id': group.id})
        if not self._shahtaj_is_syncing_taxes():
            self._shahtaj_sync_copies_and_products()
        return res

    def unlink(self):
        if not self._shahtaj_is_syncing_taxes() and not self.env.su:
            self._shahtaj_assert_can_manage_tax_master()
        copies = self.env['account.tax'].sudo().with_context(
            active_test=False,
            shahtaj_syncing_distributor_taxes=True,
        ).search([('shahtaj_source_tax_id', 'in', self.ids)])
        if copies:
            copies.unlink()
        return super().unlink()

    def _shahtaj_sync_copies_and_products(self):
        """Keep Dist copies and shared product taxes aligned with HQ taxes."""
        self.env['res.company'].sudo()._shahtaj_sync_all_distributor_taxes()

    @api.model
    def _shahtaj_hq_taxes(self):
        hq = self.env['res.company']._shahtaj_main_company()
        if not hq:
            return self.browse()
        return self.sudo().with_context(active_test=False).search([
            ('company_id', '=', hq.id),
            ('shahtaj_source_tax_id', '=', False),
        ])
