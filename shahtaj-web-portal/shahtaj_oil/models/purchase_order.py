# -*- coding: utf-8 -*-
"""Shahtaj purchase orders: Dist always buys from HQ (single vendor)."""
from odoo import _, api, models
from odoo.exceptions import UserError


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    @api.model
    def _shahtaj_force_hq_vendor_vals(self, vals):
        """Overwrite partner_id with HQ company partner for Shahtaj POs."""
        vals = dict(vals or {})
        hq = self.env['res.company']._shahtaj_hq_vendor_partner()
        if not hq:
            raise UserError(_(
                'Headquarters vendor is not configured. '
                'Ensure the main company has a contact partner.'
            ))
        vals['partner_id'] = hq.id
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        prepared = [self._shahtaj_force_hq_vendor_vals(vals) for vals in vals_list]
        return super().create(prepared)

    def write(self, vals):
        vals = dict(vals or {})
        if 'partner_id' in vals:
            hq = self.env['res.company']._shahtaj_hq_vendor_partner()
            if hq and vals.get('partner_id') != hq.id:
                vals['partner_id'] = hq.id
        return super().write(vals)
