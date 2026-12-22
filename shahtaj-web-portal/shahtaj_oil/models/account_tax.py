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

    @api.model_create_multi
    def create(self, vals_list):
        if not self._shahtaj_is_syncing_taxes():
            self._shahtaj_assert_can_manage_tax_master()
            hq = self.env['res.company']._shahtaj_main_company()
            prepared = []
            for vals in vals_list:
                vals = dict(vals)
                if hq:
                    vals['company_id'] = hq.id
                prepared.append(vals)
            vals_list = prepared
        taxes = super().create(vals_list)
        if not self._shahtaj_is_syncing_taxes():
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
