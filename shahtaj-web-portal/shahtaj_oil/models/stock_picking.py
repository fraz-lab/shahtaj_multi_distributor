# -*- coding: utf-8 -*-
"""Process incoming purchase receipts to update Weighted Average Cost (AVCO) in real time."""
from odoo import api, fields, models
from odoo.tools import float_compare


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    shahtaj_avco_processed = fields.Boolean(
        string='Shahtaj AVCO Processed',
        default=False,
        copy=False,
    )
    shahtaj_receiver_name = fields.Char(
        string='Receiver Name',
        copy=False,
        help='Person who received stock (DM job delivery / walk-in proof).',
    )
    shahtaj_delivery_proof_image = fields.Image(
        string='Delivery Proof Photo',
        max_width=1920,
        max_height=1920,
        copy=False,
        help='Photo of delivered stock handoff (DM delivery proof).',
    )

    def button_validate(self):
        po_transfers = self.filtered(lambda p: p._shahtaj_is_distributor_po_transfer())
        if po_transfers:
            po_transfers.check_access('write')
            po_transfers.sudo()._shahtaj_prepare_distributor_po_transfer()
        res = super().button_validate()
        self._shahtaj_process_incoming_avco()
        return res

    def _shahtaj_is_distributor_po_transfer(self):
        """Dist incoming PO receipt or its vendor return."""
        self.ensure_one()
        if not self.company_id.shahtaj_is_distributor_company:
            return False
        if self.purchase_id:
            return True
        if self.return_id and (
            self.return_id.purchase_id
            or self.return_id.picking_type_code == 'incoming'
        ):
            return True
        return False

    def _shahtaj_prepare_distributor_po_transfer(self):
        """Make Dist PO receipts validatable: Vendors source + Done qty.

        Inter-company transit cannot reserve stock unless HQ delivered into it.
        Portal Validate also never copies Ordered qty into Done qty.
        """
        supplier, _customer = self.env['res.company']._shahtaj_standard_partner_stock_locations()
        for picking in self:
            if picking.state in ('done', 'cancel'):
                continue
            if not picking._shahtaj_is_distributor_po_transfer():
                continue
            picking.company_id.sudo()._shahtaj_ensure_hq_vendor_stock_locations()
            picking._shahtaj_retarget_transit_locations(supplier)
            if picking.state == 'draft':
                picking.action_confirm()
            if picking.move_ids.filtered(lambda m: m.state not in ('draft', 'cancel', 'done')):
                picking.action_assign()
            for move in picking.move_ids.filtered(lambda m: m.state not in ('done', 'cancel')):
                rounding = move.product_uom.rounding or 0.01
                if (
                    float_compare(move.quantity, 0.0, precision_rounding=rounding) <= 0
                    and float_compare(move.product_uom_qty, 0.0, precision_rounding=rounding) > 0
                ):
                    move.quantity = move.product_uom_qty
                if not move.picked:
                    move.picked = True
        return True

    def _shahtaj_retarget_transit_locations(self, supplier_location):
        """Point Dist PO receipt/return off empty transit onto Vendors."""
        self.ensure_one()
        if not supplier_location:
            return
        source_is_transit = self.location_id.usage == 'transit'
        dest_is_transit = self.location_dest_id.usage == 'transit'
        if not source_is_transit and not dest_is_transit:
            return
        if self.state not in ('draft', 'done', 'cancel'):
            self.do_unreserve()
        vals = {}
        if source_is_transit:
            vals['location_id'] = supplier_location.id
        if dest_is_transit:
            vals['location_dest_id'] = supplier_location.id
        if vals:
            self.write(vals)
        moves = self.move_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
        move_vals = {}
        if source_is_transit:
            move_vals['location_id'] = supplier_location.id
        if dest_is_transit:
            move_vals['location_dest_id'] = supplier_location.id
        if moves and move_vals:
            moves.write(move_vals)
        leftover_lines = self.move_line_ids.filtered(
            lambda ml: ml.state not in ('done', 'cancel')
        )
        if leftover_lines and move_vals:
            leftover_lines.write(move_vals)

    @api.model
    def _shahtaj_fix_open_distributor_po_receipts(self):
        """Upgrade: repair open Dist PO receipts stuck on transit / zero qty."""
        pickings = self.sudo().search([
            ('company_id.shahtaj_is_distributor_company', '=', True),
            ('state', 'not in', ('done', 'cancel')),
            '|',
            ('purchase_id', '!=', False),
            ('return_id', '!=', False),
        ])
        pickings.filtered(
            lambda p: p._shahtaj_is_distributor_po_transfer()
        )._shahtaj_prepare_distributor_po_transfer()
        return True

    def _shahtaj_process_incoming_avco(self):
        """When an incoming purchase receipt is validated, recalculate product AVCO and log receipt."""
        for picking in self.filtered(
            lambda p: p.state == 'done' and p.picking_type_code == 'incoming' and not p.shahtaj_avco_processed
        ):
            receipt_date = (
                picking.date_done.date()
                if picking.date_done
                else fields.Date.context_today(self)
            )
            for move in picking.move_ids.filtered(lambda m: m.state == 'done'):
                product = move.product_id
                if not product or not product.is_storable:
                    continue
                rounding = product.uom_id.rounding or 0.01
                qty_received = move.quantity or move.product_uom_qty
                if float_compare(qty_received, 0.0, precision_rounding=rounding) <= 0:
                    continue

                po_line = move.purchase_line_id
                if po_line:
                    discount = getattr(po_line, 'discount', 0.0) or 0.0
                    unit_price = po_line.price_unit * (1.0 - discount / 100.0)
                else:
                    unit_price = product.standard_price or 0.0

                product.product_tmpl_id._shahtaj_apply_avco_receipt(
                    incoming_qty=qty_received,
                    incoming_unit_cost=unit_price,
                    source='add_stock',
                    receipt_date=receipt_date,
                )
            picking.sudo().write({'shahtaj_avco_processed': True})
