# -*- coding: utf-8 -*-
"""Simplified product defaults for Shahtaj distributors."""
from odoo import _, api, fields, models, SUPERUSER_ID
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import float_compare, float_is_zero, float_round

SHAHTAJ_SALE_UOMS = [
    ('kg', 'Kilogram (kg)'),
    ('ton', 'Ton'),
    ('litre', 'Litre'),
    ('piece', 'Piece'),
]

SHAHTAJ_UOM_XML_IDS = {
    'kg': 'uom.product_uom_kgm',
    'ton': 'uom.product_uom_ton',
    'litre': 'uom.product_uom_litre',
    'piece': 'uom.product_uom_unit',
}

SHAHTAJ_DEFAULT_KG_PER_UNIT = {
    'kg': 1.0,
    'ton': 1000.0,
    'litre': 1.0,
    'piece': 1.0,
}


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    shahtaj_sale_uom = fields.Selection(
        SHAHTAJ_SALE_UOMS,
        string='Selling Unit',
        default='piece',
        required=True,
        help='Unit order bookers use when booking this product (fixed per product).',
    )
    shahtaj_kg_per_unit = fields.Float(
        string='Kg per Unit',
        default=1.0,
        digits=(16, 4),
        help=(
            'Kilograms represented by one selling unit. '
            'Used for weight-based targets (e.g. 1 ton = 1000 kg, 1 piece = 0.5 kg).'
        ),
    )
    shahtaj_qty_bookable = fields.Float(
        string='Available to Book',
        compute='_compute_shahtaj_qty_bookable',
        digits='Product Unit of Measure',
        help=(
            'Quantity order bookers can still place on visits: '
            'on-hand minus open visit carts and undelivered confirmed sales orders.'
        ),
    )
    shahtaj_unit_margin = fields.Float(
        string='Unit Profit',
        compute='_compute_shahtaj_margin',
        digits='Product Price',
        help='Sales price minus cost price per unit.',
    )
    shahtaj_margin_percent = fields.Float(
        string='Margin %',
        compute='_compute_shahtaj_margin',
        digits=(16, 1),
    )
    shahtaj_qty_sold = fields.Float(
        string='Qty Delivered (Sold)',
        compute='_compute_shahtaj_stock_stats',
        digits='Product Unit of Measure',
        help='Quantity delivered to shops from confirmed sales orders.',
    )
    shahtaj_qty_received = fields.Float(
        string='Qty Received',
        compute='_compute_shahtaj_stock_stats',
        digits='Product Unit of Measure',
        help='Total stock received into your warehouse (from Add Stock and opening stock).',
    )
    shahtaj_payable_to_manufacturer = fields.Monetary(
        string='Stock Purchased Value',
        compute='_compute_shahtaj_stock_stats',
        currency_field='currency_id',
        help='Lifetime stock received at frozen receipt cost (purchase value, not cash paid).',
    )
    shahtaj_vendor_id = fields.Many2one(
        'res.partner',
        string='Primary Vendor',
        domain=[('supplier_rank', '>', 0), ('is_shahtaj_shop', '=', False)],
        index=True,
        help='Always the HQ / manufacturer company. Dist buys from HQ only.',
    )
    shahtaj_vendor_name = fields.Char(
        string='Vendor',
        related='shahtaj_vendor_id.name',
        readonly=True,
    )
    shahtaj_catalog_readonly = fields.Boolean(
        string='Catalog Read-only',
        compute='_compute_shahtaj_catalog_readonly',
        help='Technical: True when the current user cannot edit HQ product master data.',
    )

    @api.depends_context('uid')
    def _compute_shahtaj_catalog_readonly(self):
        user = self.env.user
        can_manage = bool(
            self.env.su
            or user.has_group('base.group_system')
            or user.has_group('shahtaj_oil.group_shahtaj_manufacturer')
            or (
                user.has_group('product.group_product_manager')
                and not (
                    user.has_group('shahtaj_oil.group_shahtaj_distributor')
                    or user.has_group('shahtaj_oil.group_shahtaj_manager')
                    or user.has_group('shahtaj_oil.group_shahtaj_kpo')
                    or user.has_group('shahtaj_oil.group_shahtaj_warehouse')
                    or user.has_group('shahtaj_oil.group_shahtaj_office_ops')
                )
            )
        )
        for template in self:
            template.shahtaj_catalog_readonly = not can_manage

    def _shahtaj_hq_catalog_price(self):
        """Network Dist purchase price = HQ company cost (company-dependent)."""
        self.ensure_one()
        hq = self.env['res.company']._shahtaj_main_company()
        template = self.sudo()
        if hq:
            template = template.with_company(hq)
        return template.standard_price or 0.0

    def _sync_shahtaj_supplierinfo(self):
        """Keep HQ vendor pricelist aligned with network Dist purchase price (Cost)."""
        SupplierInfo = self.env['product.supplierinfo'].sudo()
        for template in self:
            vendor = template.shahtaj_vendor_id
            if vendor:
                price = template._shahtaj_hq_catalog_price()
                existing = template.sudo().seller_ids.filtered(lambda s: s.partner_id == vendor)
                if existing:
                    # Drop duplicate vendor rows; keep one HQ price.
                    (existing - existing[:1]).unlink()
                    existing[:1].write({'price': price, 'min_qty': 1.0})
                else:
                    template.sudo().seller_ids.unlink()
                    SupplierInfo.create({
                        'product_tmpl_id': template.id,
                        'partner_id': vendor.id,
                        'min_qty': 1.0,
                        'price': price,
                    })
            else:
                template.sudo().seller_ids.unlink()

    @api.depends('list_price', 'standard_price')
    def _compute_shahtaj_margin(self):
        for template in self:
            cost = template.standard_price or 0.0
            price = template.list_price or 0.0
            template.shahtaj_unit_margin = price - cost
            template.shahtaj_margin_percent = (
                ((price - cost) / price) * 100.0 if price else 0.0
            )

    @api.depends('product_variant_ids')
    def _compute_shahtaj_stock_stats(self):
        templates = self.filtered('id')
        for template in self - templates:
            template.shahtaj_qty_sold = 0.0
            template.shahtaj_qty_received = 0.0
            template.shahtaj_payable_to_manufacturer = 0.0
        if not templates:
            return

        variant_ids = templates.mapped('product_variant_ids').ids
        # Sold/received aggregates are operational stock stats. Receipt model ACL is
        # Dist-financial only — sudo so Warehouse (and similar) can open Stock Overview
        # without inheriting financial access. Payable value is still UI-gated.
        SaleLine = self.env['sale.order.line'].sudo()
        sold_groups = SaleLine.read_group(
            domain=[
                ('product_id', 'in', variant_ids),
                ('order_id.state', 'in', ('sale', 'done')),
            ],
            fields=['qty_delivered'],
            groupby=['product_id'],
            lazy=False,
        )
        sold_by_variant = {
            group['product_id'][0]: group['qty_delivered']
            for group in sold_groups if group.get('product_id')
        }

        Receipt = self.env['shahtaj.stock.receipt'].sudo()
        received_groups = Receipt.read_group(
            [('product_id', 'in', variant_ids)],
            ['qty:sum', 'subtotal:sum'],
            ['product_id'],
            lazy=False,
        )
        received_qty_by_variant = {
            group['product_id'][0]: group['qty']
            for group in received_groups if group.get('product_id')
        }
        purchased_by_variant = {
            group['product_id'][0]: group['subtotal']
            for group in received_groups if group.get('product_id')
        }

        for template in templates:
            variants = template.product_variant_ids
            sold = sum(sold_by_variant.get(v.id, 0.0) for v in variants)
            received = sum(received_qty_by_variant.get(v.id, 0.0) for v in variants)
            purchased = sum(purchased_by_variant.get(v.id, 0.0) for v in variants)
            template.shahtaj_qty_sold = sold
            template.shahtaj_qty_received = received
            template.shahtaj_payable_to_manufacturer = purchased

    @api.depends('qty_available', 'product_variant_ids')
    def _compute_shahtaj_qty_bookable(self):
        for template in self:
            variant = template.product_variant_id
            if variant:
                bookable = variant._get_shahtaj_bookable_qty()
                if bookable is not None:
                    template.shahtaj_qty_bookable = bookable
                else:
                    # Non-storable: fall back to on-hand without stock.move ACL issues.
                    template.shahtaj_qty_bookable = template.sudo().qty_available
            else:
                template.shahtaj_qty_bookable = 0.0

    def shahtaj_stock_occupation(self):
        """Portal Stock Overview: occupation drill-down for this product."""
        self.ensure_one()
        variant = self.product_variant_id
        if not variant:
            raise UserError(_('No product variant found for stock occupation.'))
        return variant.shahtaj_stock_occupation()

    def _shahtaj_needs_stock_qty_sudo(self):
        """Roles without stock.user ACL still need on-hand qty on product lists."""
        if self.env.su:
            return False
        user = self.env.user
        if user.has_group('stock.group_stock_user'):
            return False
        return (
            user.has_group('shahtaj_oil.group_shahtaj_office_ops')
            or user.has_group('shahtaj_oil.group_shahtaj_order_booker')
            or user.has_group('shahtaj_oil.group_shahtaj_warehouse')
            or user.has_group('shahtaj_oil.group_shahtaj_warehouse_acl')
        )

    def _compute_quantities(self):
        # Template qty aggregates variant reads; those hit stock.move with compute_sudo=False.
        if self._shahtaj_needs_stock_qty_sudo():
            return super(ProductTemplate, self.sudo())._compute_quantities()
        return super()._compute_quantities()

    def _compute_nbr_moves(self):
        if self._shahtaj_needs_stock_qty_sudo():
            return super(ProductTemplate, self.sudo())._compute_nbr_moves()
        return super()._compute_nbr_moves()

    @api.constrains('shahtaj_kg_per_unit')
    def _check_shahtaj_kg_per_unit(self):
        for template in self:
            if float_compare(template.shahtaj_kg_per_unit, 0.0, precision_digits=4) <= 0:
                raise ValidationError(_(
                    'Kg per unit must be greater than zero for product "%(product)s".',
                    product=template.display_name,
                ))

    @api.onchange('shahtaj_sale_uom')
    def _onchange_shahtaj_sale_uom(self):
        if self.shahtaj_sale_uom:
            self.shahtaj_kg_per_unit = SHAHTAJ_DEFAULT_KG_PER_UNIT.get(
                self.shahtaj_sale_uom, 1.0,
            )

    @api.model
    def _shahtaj_uom_for_sale_uom(self, sale_uom):
        xml_id = SHAHTAJ_UOM_XML_IDS.get(sale_uom)
        if xml_id:
            uom = self.env.ref(xml_id, raise_if_not_found=False)
            if uom:
                return uom
        name_map = {
            'kg': 'kg',
            'ton': 't',
            'litre': 'L',
            'piece': 'Units',
        }
        return self.env['uom.uom'].search([
            ('name', 'ilike', name_map.get(sale_uom, sale_uom)),
        ], limit=1)

    def _shahtaj_get_kg_per_unit(self):
        """Return kg equivalent for one selling unit of this template."""
        self.ensure_one()
        return self.shahtaj_kg_per_unit or SHAHTAJ_DEFAULT_KG_PER_UNIT.get(
            self.shahtaj_sale_uom, 1.0,
        )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if self.env.context.get('shahtaj_simple_product'):
            # Prefill UI defaults only — create() must not re-apply tax if user cleared it.
            defaults = self._shahtaj_product_vals({}, apply_tax_default=True)
            for key in (
                'type', 'sale_ok', 'purchase_ok', 'is_storable', 'tracking',
                'categ_id', 'shahtaj_sale_uom', 'shahtaj_kg_per_unit', 'uom_id',
                'taxes_id',
            ):
                if key in fields_list and key not in res and defaults.get(key) is not None:
                    res[key] = defaults[key]
        return res

    @api.model
    def _get_shahtaj_default_category(self):
        category = self.env.ref(
            'shahtaj_oil.product_category_shahtaj',
            raise_if_not_found=False,
        )
        if category:
            return category
        return self.env['product.category'].search([
            ('name', '=', 'Shahtaj Products'),
        ], limit=1)

    @api.model
    def _get_shahtaj_default_sale_taxes(self):
        company = self.env.company
        if company.account_sale_tax_id and company.account_sale_tax_id.company_id == company:
            return company.account_sale_tax_id
        return self.env['account.tax'].search([
            ('type_tax_use', '=', 'sale'),
            ('company_id', '=', company.id),
            ('active', '=', True),
        ], limit=1)

    @api.model
    def get_shahtaj_default_tax_ids(self):
        """OWL/API helper: default customer tax ids for new products."""
        return self._get_shahtaj_default_sale_taxes().ids

    @api.model
    def get_shahtaj_sale_tax_options(self):
        """Sale tax choices for distributor product forms."""
        taxes = self.env['account.tax'].search([
            ('type_tax_use', '=', 'sale'),
            ('company_id', '=', self.env.company.id),
            ('active', '=', True),
        ], order='sequence, name')
        default_tax = self._get_shahtaj_default_sale_taxes()
        return [{
            'id': tax.id,
            'name': tax.name,
            'amount': tax.amount,
            'amount_type': tax.amount_type,
            'is_default': tax.id in default_tax.ids,
        } for tax in taxes]

    @api.model
    def _ensure_shahtaj_category_accounts(self):
        """Link income account on the Shahtaj category once CoA exists."""
        category = self._get_shahtaj_default_category()
        if not category:
            return category
        if category.property_account_income_categ_id:
            return category
        income = self.env['account.account'].search([
            ('company_ids', 'in', self.env.company.id),
            ('account_type', '=', 'income'),
        ], limit=1)
        if income:
            category.sudo().property_account_income_categ_id = income
        return category

    @api.model
    def _shahtaj_setup_category_accounts(self):
        """Called from data on module install/upgrade."""
        self._ensure_shahtaj_category_accounts()

    @api.model
    def _shahtaj_product_vals(self, vals, apply_tax_default=False):
        """Merge Shahtaj defaults into product create values.

        Tax defaults are only for form prefills (`default_get`). On create we must
        respect an empty Customer Taxes selection — re-injecting company tax when
        `taxes_id` is omitted is what made "clear tax" fail after save.
        """
        vals = dict(vals)
        category = self._ensure_shahtaj_category_accounts()
        vals.setdefault('type', 'consu')
        vals.setdefault('sale_ok', True)
        vals.setdefault('purchase_ok', True)
        vals.setdefault('is_storable', True)
        vals.setdefault('tracking', 'none')
        # DM flow invoices confirmed orders before physical delivery — always ordered qty.
        vals['invoice_policy'] = 'order'
        vals.setdefault('purchase_method', 'receive')
        sale_uom = vals.get('shahtaj_sale_uom', 'piece')
        vals.setdefault('shahtaj_sale_uom', sale_uom)
        vals.setdefault(
            'shahtaj_kg_per_unit',
            SHAHTAJ_DEFAULT_KG_PER_UNIT.get(sale_uom, 1.0),
        )
        if 'uom_id' not in vals:
            uom = self._shahtaj_uom_for_sale_uom(sale_uom)
            if uom:
                vals['uom_id'] = uom.id
        if category:
            vals.setdefault('categ_id', category.id)
        if apply_tax_default and 'taxes_id' not in vals:
            tax = self._get_shahtaj_default_sale_taxes()
            if tax:
                vals['taxes_id'] = [(6, 0, tax.ids)]
        return vals

    def write(self, vals):
        vals = dict(vals)
        if 'shahtaj_sale_uom' in vals and 'shahtaj_kg_per_unit' not in vals:
            vals.setdefault(
                'shahtaj_kg_per_unit',
                SHAHTAJ_DEFAULT_KG_PER_UNIT.get(vals['shahtaj_sale_uom'], 1.0),
            )
        if 'shahtaj_sale_uom' in vals and 'uom_id' not in vals:
            uom = self._shahtaj_uom_for_sale_uom(vals['shahtaj_sale_uom'])
            if uom:
                vals['uom_id'] = uom.id
        # Singular manufacturer: vendor is always HQ company partner.
        if 'shahtaj_vendor_id' in vals and not self.env.context.get('shahtaj_skip_hq_vendor'):
            hq = self.env['res.company']._shahtaj_hq_vendor_partner()
            if hq:
                vals['shahtaj_vendor_id'] = hq.id
        # DM flow invoices confirmed orders before physical delivery.
        vals['invoice_policy'] = 'order'

        # Catalog identity fields: Dist must not redefine HQ products.
        catalog_keys = {
            'name', 'list_price', 'standard_price', 'taxes_id', 'uom_id',
            'shahtaj_sale_uom', 'shahtaj_kg_per_unit', 'shahtaj_vendor_id',
            'barcode', 'default_code', 'categ_id', 'type', 'is_storable',
            'sale_ok', 'purchase_ok', 'image_1920', 'company_id', 'active',
        }
        if catalog_keys & set(vals) and not self.env.context.get('shahtaj_skip_catalog_guard'):
            # Stock receipt may update AVCO cost for Dist without catalog rights.
            if not (
                set(vals.keys()) <= {'standard_price', 'invoice_policy'}
                and self.env.context.get('shahtaj_stock_receipt')
            ):
                self._shahtaj_assert_can_manage_catalog()

        # Custom-portal distributors may lack stock.move ACL; elevate after checks.
        needs_sudo = self._shahtaj_distributor_needs_stock_sudo()
        if needs_sudo:
            self.check_access('write')
            res = super(ProductTemplate, self.sudo()).write(vals)
        else:
            res = super().write(vals)
        # Core archives variants when template is archived, but does not restore
        # them when the template is unarchived — keep active flags in sync.
        if vals.get('active') is True:
            templates = self.sudo() if needs_sudo else self
            inactive_variants = templates.with_context(active_test=False).mapped(
                'product_variant_ids',
            ).filtered(lambda variant: not variant.active)
            if inactive_variants:
                inactive_variants.write({'active': True})
        if 'shahtaj_vendor_id' in vals or 'standard_price' in vals:
            self._sync_shahtaj_supplierinfo()
        if (
            not self.env.context.get('shahtaj_skip_tax_realign')
            and ({'taxes_id', 'supplier_taxes_id'} & set(vals))
        ):
            self._shahtaj_realign_shared_product_taxes()
        return res
    def _shahtaj_realign_shared_product_taxes(self):
        """Keep HQ taxes on shared products and attach each Dist company copy.

        Dist sales can only use Dist-company taxes. HQ catalog edits still pick
        the HQ tax; this adds the matching Dist copies without dropping HQ.
        """
        if self.env.context.get('shahtaj_skip_tax_realign'):
            return
        hq = self.env['res.company']._shahtaj_main_company()
        if not hq:
            return
        Tax = self.env['account.tax'].sudo().with_context(active_test=False)
        products = (self or self.sudo().search([
            ('company_id', '=', False),
            '|', ('sale_ok', '=', True), ('purchase_ok', '=', True),
        ])).sudo().with_context(active_test=False)
        for product in products:
            sale_hq = product.taxes_id.filtered(lambda tax: tax.company_id.id == hq.id)
            if not sale_hq:
                sale_hq = product.taxes_id.mapped('shahtaj_source_tax_id').filtered(
                    lambda tax: tax.company_id.id == hq.id
                )
            purchase_hq = product.supplier_taxes_id.filtered(
                lambda tax: tax.company_id.id == hq.id
            )
            if not purchase_hq:
                purchase_hq = product.supplier_taxes_id.mapped(
                    'shahtaj_source_tax_id'
                ).filtered(lambda tax: tax.company_id.id == hq.id)
            sale_copies = Tax.search([
                ('shahtaj_source_tax_id', 'in', sale_hq.ids),
            ]) if sale_hq else Tax.browse()
            purchase_copies = Tax.search([
                ('shahtaj_source_tax_id', 'in', purchase_hq.ids),
            ]) if purchase_hq else Tax.browse()
            sale_ids = (sale_hq | sale_copies).ids
            purchase_ids = (purchase_hq | purchase_copies).ids
            vals = {}
            if set(product.taxes_id.ids) != set(sale_ids):
                vals['taxes_id'] = [(6, 0, sale_ids)]
            if set(product.supplier_taxes_id.ids) != set(purchase_ids):
                vals['supplier_taxes_id'] = [(6, 0, purchase_ids)]
            if vals:
                product.with_context(
                    shahtaj_skip_tax_realign=True,
                    shahtaj_skip_catalog_guard=True,
                ).write(vals)

    def _shahtaj_assert_can_manage_catalog(self):
        """HQ / Admin own product master data. Dist may only read and raise POs."""
        user = self.env.user
        if self.env.su or user.has_group('base.group_system'):
            return
        if user.has_group('shahtaj_oil.group_shahtaj_manufacturer'):
            return
        if user.has_group('product.group_product_manager') and not (
            user.has_group('shahtaj_oil.group_shahtaj_distributor')
            or user.has_group('shahtaj_oil.group_shahtaj_manager')
            or user.has_group('shahtaj_oil.group_shahtaj_kpo')
            or user.has_group('shahtaj_oil.group_shahtaj_warehouse')
            or user.has_group('shahtaj_oil.group_shahtaj_office_ops')
        ):
            return
        raise AccessError(_(
            'Only the manufacturer / HQ can create or change product definitions. '
            'Distributors order stock with a Purchase Order from the product catalog.'
        ))

    def action_shahtaj_create_po_from_products(self):
        """Open a draft PO for selected catalog products (Dist order-from-list).

        Vendor is always HQ — singular manufacturer process.
        """
        templates = self.filtered(
            lambda t: t.purchase_ok and t.default_code != 'SHAHTAJ-LEGACY'
        )
        if not templates:
            raise UserError(_('Select at least one purchasable product.'))

        hq = self.env['res.company']._shahtaj_hq_vendor_partner()
        if not hq:
            raise UserError(_(
                'Headquarters vendor is not configured. '
                'Ensure the main company has a contact partner.'
            ))

        OrderLine = []
        for tmpl in templates:
            variant = tmpl.product_variant_id
            if not variant:
                continue
            OrderLine.append((0, 0, {
                'product_id': variant.id,
                'name': tmpl.display_name,
                'product_qty': 1.0,
                'price_unit': tmpl._shahtaj_hq_catalog_price(),
                'product_uom_id': tmpl.uom_id.id,
                'date_planned': fields.Datetime.now(),
            }))
        if not OrderLine:
            raise UserError(_('No product variants found for the selection.'))

        po = self.env['purchase.order'].create({
            'partner_id': hq.id,
            'company_id': self.env.company.id,
            'order_line': OrderLine,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Purchase Order'),
            'res_model': 'purchase.order',
            'res_id': po.id,
            'view_mode': 'form',
            'target': 'current',
        }

    @api.model_create_multi
    def create(self, vals_list):
        self._shahtaj_assert_can_manage_catalog()
        hq = self.env['res.company']._shahtaj_hq_vendor_partner()
        # HQ catalog: leave company empty so every Dist can see shared products.
        # Primary vendor is always the HQ company partner.
        if self.env.user.has_group('shahtaj_oil.group_shahtaj_manufacturer'):
            for vals in vals_list:
                vals.setdefault('company_id', False)
                if hq:
                    vals['shahtaj_vendor_id'] = hq.id
        elif hq:
            for vals in vals_list:
                vals['shahtaj_vendor_id'] = hq.id
        if self.env.context.get('shahtaj_simple_product'):
            vals_list = [
                self._shahtaj_product_vals(vals, apply_tax_default=False)
                for vals in vals_list
            ]
            # Prefill only for the form. On create, missing taxes_id usually means
            # the user cleared Customer Taxes (empty many2many is often omitted) —
            # write an explicit empty command so company/core defaults cannot reattach.
            for vals in vals_list:
                if 'taxes_id' not in vals:
                    vals['taxes_id'] = [(5, 0, 0)]
                else:
                    # Normalize empty set commands so [(6, 0, [])] stays empty.
                    commands = vals.get('taxes_id') or []
                    if (
                        isinstance(commands, (list, tuple))
                        and len(commands) == 1
                        and commands[0][:2] == (6, 0)
                        and not commands[0][2]
                    ):
                        vals['taxes_id'] = [(5, 0, 0)]
        else:
            vals_list = [dict(vals) for vals in vals_list]
            for vals in vals_list:
                if vals.get('shahtaj_sale_uom') and 'uom_id' not in vals:
                    uom = self._shahtaj_uom_for_sale_uom(vals['shahtaj_sale_uom'])
                    if uom:
                        vals['uom_id'] = uom.id
        # Enforce ordered-qty invoicing on every product create (portal / native / import).
        for vals in vals_list:
            vals['invoice_policy'] = 'order'
        # KPO can create products but lacks Inventory groups. Stock hooks on
        # create (variant, routes) run with elevated rights after the ACL check.
        needs_sudo = self._shahtaj_distributor_needs_stock_sudo()
        if needs_sudo:
            self.check_access('create')
            products = super(ProductTemplate, self.sudo()).create(vals_list)
        else:
            products = super().create(vals_list)
        products._sync_shahtaj_supplierinfo()
        products._shahtaj_realign_shared_product_taxes()
        # Portal create passes opening qty in context so stock is set in the same
        # request (avoids a fragile follow-up RPC after create).
        initial_qty = self.env.context.get('shahtaj_initial_on_hand')
        if initial_qty is not None:
            try:
                initial_qty = float(initial_qty)
            except (TypeError, ValueError):
                initial_qty = 0.0
            if float_compare(initial_qty, 0.0, precision_digits=4) > 0:
                for product in products.filtered('is_storable'):
                    product.action_shahtaj_set_on_hand_qty(
                        initial_qty,
                        receipt_source='opening',
                    )
        return products

    def _shahtaj_log_stock_receipt(self, qty, unit_cost=None, source='add_stock', receipt_date=None):
        """Record manufacturer stock receipt with frozen unit cost."""
        self.ensure_one()
        if float_compare(qty, 0.0, precision_rounding=self.uom_id.rounding) <= 0:
            return
        variant = self.product_variant_id
        # Receipt ACL stays on the financial group. Distributors and KPO still
        # receive stock from the portal, so log with elevated rights only here.
        Receipt = self.env['shahtaj.stock.receipt']
        user = self.env.user
        if (
            user.has_group('shahtaj_oil.group_shahtaj_office_ops')
            or user.has_group('shahtaj_oil.group_shahtaj_kpo')
            or user.has_group('shahtaj_oil.group_shahtaj_manufacturer')
        ):
            Receipt = Receipt.sudo()
        Receipt.create({
            'product_id': variant.id,
            'qty': qty,
            'unit_cost': (
                unit_cost if unit_cost is not None else (self.standard_price or 0.0)
            ),
            'source': source,
            'receipt_date': receipt_date or fields.Date.context_today(self),
        })

    def _shahtaj_apply_avco_receipt(self, incoming_qty, incoming_unit_cost, source='add_stock', receipt_date=None):
        """Update product Weighted Average Cost (AVCO) and log stock receipt.

        Formula:
        New Cost = ((Current On-Hand Qty * Current Cost) + (Incoming Qty * Incoming Unit Price)) / (Current On-Hand Qty + Incoming Qty)
        """
        self.ensure_one()
        rounding = self.uom_id.rounding or 0.01
        if float_compare(incoming_qty, 0.0, precision_rounding=rounding) <= 0:
            return
        if incoming_unit_cost is None or incoming_unit_cost < 0:
            incoming_unit_cost = self.standard_price or 0.0

        current_qty = self.sudo().qty_available
        # When called after stock move validation, current_qty already includes incoming_qty
        on_hand_before = max(current_qty - incoming_qty, 0.0)
        current_cost = self.standard_price or 0.0

        if float_compare(on_hand_before, 0.0, precision_rounding=rounding) <= 0 or float_is_zero(current_cost, precision_digits=4):
            new_cost = float(incoming_unit_cost)
        else:
            total_old_val = on_hand_before * current_cost
            total_new_val = incoming_qty * float(incoming_unit_cost)
            total_qty = on_hand_before + incoming_qty
            if total_qty > 0:
                new_cost = (total_old_val + total_new_val) / total_qty
            else:
                new_cost = float(incoming_unit_cost)

        new_cost = float_round(new_cost, precision_digits=2)
        if float_compare(new_cost, self.standard_price, precision_digits=2) != 0:
            self.sudo().with_context(shahtaj_stock_receipt=True).write({
                'standard_price': new_cost,
            })

        self._shahtaj_log_stock_receipt(
            qty=incoming_qty,
            unit_cost=incoming_unit_cost,
            source=source,
            receipt_date=receipt_date,
        )

    def _shahtaj_distributor_needs_stock_sudo(self):
        """Roles without Inventory app groups still create/update storable products."""
        user = self.env.user
        if self.env.su:
            return False
        if user.has_group('stock.group_stock_user'):
            return False
        return (
            user.has_group('shahtaj_oil.group_shahtaj_office_ops')
            or user.has_group('shahtaj_oil.group_shahtaj_kpo')
            or user.has_group('shahtaj_oil.group_shahtaj_manufacturer')
        )

    def _shahtaj_ensure_distributor_stock_access(self):
        """Only Shahtaj distributors (or real Inventory users) may use stock helpers."""
        user = self.env.user
        if self.env.su:
            return
        if user.has_group('stock.group_stock_user'):
            return
        if user.has_group('shahtaj_oil.group_shahtaj_office_ops'):
            return
        raise AccessError(_(
            'Only distributors can adjust Shahtaj warehouse stock from the portal.'
        ))

    def action_shahtaj_set_on_hand_qty(self, quantity, receipt_source=None):
        """Set absolute on-hand quantity in the main warehouse."""
        self.ensure_one()
        self._shahtaj_ensure_distributor_stock_access()
        if not self.is_storable:
            raise UserError(_('Enable inventory tracking before setting stock.'))

        # Elevate only the inventory apply: custom-portal users intentionally do not
        # have stock.move ACL (native Inventory menus stay hidden).
        stock_self = self.sudo() if self._shahtaj_distributor_needs_stock_sudo() else self
        warehouse = stock_self.env['stock.warehouse'].search([
            ('company_id', '=', self.env.company.id),
        ], limit=1)
        if not warehouse:
            raise UserError(_(
                'No warehouse found for company "%(company)s".',
                company=self.env.company.display_name,
            ))
        old_qty = stock_self.qty_available
        variant = stock_self.product_variant_id
        # Odoo enables inventory_mode only when env.user has stock.group_stock_user.
        # Portal distributors do not; sudo() also keeps the same user. Without that
        # mode, create() inserts a NEW empty quant and _apply_inventory adds the
        # full target qty on top of existing stock (e.g. 70 + 75 = 145).
        # Run as SUPERUSER so create merges the existing warehouse quant like native
        # "On Hand" edit, then applies only the difference.
        stock_self.env['stock.quant'].with_user(SUPERUSER_ID).with_context(
            inventory_mode=True,
            from_inverse_qty=True,
        ).create({
            'product_id': variant.id,
            'location_id': warehouse.lot_stock_id.id,
            'inventory_quantity': quantity,
        })._apply_inventory()

        if not self.env.context.get('shahtaj_skip_receipt_log'):
            delta = quantity - old_qty
            if float_compare(delta, 0.0, precision_rounding=self.uom_id.rounding) > 0:
                source = receipt_source
                if source is None:
                    source = 'opening' if float_is_zero(
                        old_qty, precision_rounding=self.uom_id.rounding,
                    ) else 'adjustment'
                self._shahtaj_log_stock_receipt(delta, source=source)

    def action_shahtaj_add_on_hand_qty(self, quantity, unit_cost=None):
        """Increase on-hand quantity and update Weighted Average Cost if unit_cost is specified."""
        self.ensure_one()
        self._shahtaj_ensure_distributor_stock_access()
        if float_compare(quantity, 0.0, precision_rounding=self.uom_id.rounding) <= 0:
            raise UserError(_('Quantity to add must be greater than zero.'))
        # Read current qty with the same rights used for inventory apply.
        stock_self = self.sudo() if self._shahtaj_distributor_needs_stock_sudo() else self
        effective_cost = (
            unit_cost
            if (unit_cost is not None and float(unit_cost) > 0)
            else (self.standard_price or 0.0)
        )
        self.with_context(shahtaj_skip_receipt_log=True).action_shahtaj_set_on_hand_qty(
            stock_self.qty_available + quantity,
        )
        self._shahtaj_apply_avco_receipt(
            incoming_qty=quantity,
            incoming_unit_cost=effective_cost,
            source='add_stock',
        )
        self.env['shahtaj.activity.log'].log_business(
            operation='stock.add',
            name='Stock added',
            related_record=self,
            message=_(
                'Added %(qty)s to %(product)s (Cost: Rs. %(cost)s, New Avg: Rs. %(avg)s)',
                qty=quantity,
                product=self.display_name,
                cost=effective_cost,
                avg=self.standard_price,
            ),
        )

    def _shahtaj_add_on_hand_qty(self, quantity, unit_cost=None):
        """Backward-compatible alias used by stock wizards."""
        return self.action_shahtaj_add_on_hand_qty(quantity, unit_cost=unit_cost)