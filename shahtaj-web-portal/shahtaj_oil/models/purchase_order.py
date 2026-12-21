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

    @api.model
    def _shahtaj_prepare_dist_po_vals(self, vals):
        """Ensure Dist PO has company warehouse Receipts type (Deliver To)."""
        vals = dict(vals or {})
        company_id = vals.get('company_id') or self.env.company.id
        company = self.env['res.company'].sudo().browse(company_id)
        if not company.exists() or not company.shahtaj_is_distributor_company:
            return vals
        company._shahtaj_ensure_distributor_essentials()
        vals.setdefault('company_id', company.id)
        if not vals.get('picking_type_id'):
            picking_type = company._shahtaj_incoming_picking_type()
            if not picking_type:
                raise UserError(_(
                    'Distributor "%(company)s" has no warehouse receipt type. '
                    'Ask HQ to re-save the distributor or upgrade Shahtaj Oil.',
                    company=company.display_name,
                ))
            vals['picking_type_id'] = picking_type.id
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            vals = self._shahtaj_force_hq_vendor_vals(vals)
            vals = self._shahtaj_prepare_dist_po_vals(vals)
            prepared.append(vals)
        return super().create(prepared)

    def write(self, vals):
        vals = dict(vals or {})
        if 'partner_id' in vals:
            hq = self.env['res.company']._shahtaj_hq_vendor_partner()
            if hq and vals.get('partner_id') != hq.id:
                vals['partner_id'] = hq.id
        return super().write(vals)

    def button_confirm(self):
        dist_orders = self.filtered(
            lambda o: o.company_id.shahtaj_is_distributor_company
        )
        for order in dist_orders:
            company = order.company_id.sudo()
            company._shahtaj_ensure_distributor_essentials()
            if not order.picking_type_id:
                picking_type = company._shahtaj_incoming_picking_type()
                if picking_type:
                    order.sudo().picking_type_id = picking_type.id
            order._shahtaj_fill_missing_hq_prices()
        res = super().button_confirm()
        dist_orders._shahtaj_prepare_incoming_receipts()
        return res

    def _shahtaj_fill_missing_hq_prices(self):
        """Existing Dist POs created with 0 must pick up the HQ catalog price."""
        for order in self:
            if not order.company_id.shahtaj_is_distributor_company:
                continue
            for line in order.order_line:
                if line.display_type or not line.product_id or line.price_unit:
                    continue
                price = line.product_id.product_tmpl_id._shahtaj_hq_catalog_price()
                if price:
                    line.sudo().price_unit = price

    def _shahtaj_prepare_incoming_receipts(self):
        """After Dist PO confirm: vendor-location receipt + reserved qty."""
        pickings = self.sudo().mapped('picking_ids').filtered(
            lambda p: p.state not in ('done', 'cancel')
        )
        if pickings:
            pickings._shahtaj_prepare_distributor_po_transfer()
        return True

    @api.model
    def _shahtaj_fix_zero_dist_po_prices(self):
        """Upgrade: Dist PO lines saved with price 0 get the HQ catalog price."""
        lines = self.env['purchase.order.line'].sudo().search([
            ('order_id.company_id.shahtaj_is_distributor_company', '=', True),
            ('product_id', '!=', False),
            ('price_unit', '=', 0.0),
            ('order_id.state', 'in', ('draft', 'sent', 'to approve', 'purchase')),
        ])
        for line in lines:
            price = line.product_id.product_tmpl_id._shahtaj_hq_catalog_price()
            if price:
                line.price_unit = price
        return True


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    @api.model
    def _shahtaj_hq_price_for_product(self, product_id):
        if not product_id:
            return 0.0
        product = self.env['product.product'].sudo().browse(int(product_id))
        if not product.exists():
            return 0.0
        return product.product_tmpl_id._shahtaj_hq_catalog_price()

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            vals = dict(vals or {})
            order = False
            if vals.get('order_id'):
                order = self.env['purchase.order'].sudo().browse(vals['order_id'])
            company = (order.company_id if order else self.env.company)
            if (
                company
                and company.shahtaj_is_distributor_company
                and vals.get('product_id')
                and not vals.get('price_unit')
            ):
                vals['price_unit'] = self._shahtaj_hq_price_for_product(vals['product_id'])
            prepared.append(vals)
        return super().create(prepared)
