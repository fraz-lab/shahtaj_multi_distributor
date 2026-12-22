/** @odoo-module **/

import { Component, useState, onWillStart, onWillDestroy } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { ConfirmModal } from "../confirm_modal";
import { canManageProducts, canMutate, openPortalBusy, releaseOwnerPortalBusy } from "../../shahtaj_access";

const PRODUCT_FIELDS = [
    "id",
    "name",
    "standard_price",
    "shahtaj_sale_uom",
    "shahtaj_kg_per_unit",
    "shahtaj_vendor_id",
    "active",
    "barcode",
    "taxes_id",
];

export class HqCatalog extends Component {
    static template = "shahtaj_oil.HqCatalog";
    static components = { ConfirmModal };
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({
            isLoading: false,
            rows: [],
            vendors: [],
            hqVendor: false,
            taxes: [],
            search: "",
            showArchived: false,
            showForm: false,
            showTaxForm: false,
            editingId: null,
            editingTaxId: null,
            isSavingTax: false,
            form: this._emptyForm(),
            taxForm: this._emptyTaxForm(),
            confirmModal: {
                isOpen: false,
                title: "",
                message: "",
                onConfirm: null,
            },
        });
        onWillStart(async () => {
            await Promise.all([this.loadLookups(), this.refresh()]);
        });
        onWillDestroy(() => releaseOwnerPortalBusy(this));
    }

    get canManage() {
        return canManageProducts() && canMutate();
    }

    get filteredRows() {
        const q = (this.state.search || "").trim().toLowerCase();
        if (!q) {
            return this.state.rows;
        }
        return this.state.rows.filter((row) => {
            const vendor = Array.isArray(row.shahtaj_vendor_id)
                ? (row.shahtaj_vendor_id[1] || "")
                : "";
            return `${row.name || ""} ${vendor} ${row.barcode || ""}`
                .toLowerCase()
                .includes(q);
        });
    }

    _emptyForm() {
        return {
            name: "",
            // Single network price → Odoo Cost / Dist PO unit price.
            price: 0,
            shahtaj_sale_uom: "piece",
            shahtaj_kg_per_unit: 1,
            shahtaj_vendor_id: "",
            barcode: "",
            tax_id: "",
            track_inventory: true,
        };
    }

    _emptyTaxForm() {
        return {
            name: "",
            amount: 0,
        };
    }

    vendorLabel(row) {
        if (Array.isArray(row.shahtaj_vendor_id) && row.shahtaj_vendor_id.length) {
            return row.shahtaj_vendor_id[1];
        }
        return this.state.hqVendor?.name || "Headquarters";
    }

    get hqVendorLabel() {
        return this.state.hqVendor?.name || "Headquarters";
    }

    async loadLookups() {
        try {
            const [hqVendor, taxes] = await Promise.all([
                this.orm.call("res.company", "shahtaj_get_hq_vendor", []),
                this.orm.call("product.template", "get_shahtaj_sale_tax_options", []),
            ]);
            this.state.hqVendor = hqVendor || false;
            this.state.vendors = hqVendor && hqVendor.id
                ? [{ id: hqVendor.id, name: hqVendor.name }]
                : [];
            this.state.taxes = taxes || [];
            if (hqVendor && hqVendor.id) {
                this.state.form.shahtaj_vendor_id = String(hqVendor.id);
            }
        } catch (_error) {
            this.state.vendors = [];
            this.state.taxes = [];
            this.state.hqVendor = false;
        }
    }

    async refresh() {
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            const domain = [
                ["sale_ok", "=", true],
                ["default_code", "!=", "SHAHTAJ-LEGACY"],
            ];
            if (!this.state.showArchived) {
                domain.push(["active", "=", true]);
            }
            const rows = await this.orm.searchRead(
                "product.template",
                domain,
                PRODUCT_FIELDS,
                {
                    order: "name asc",
                    limit: 500,
                    context: { active_test: !this.state.showArchived },
                },
            );
            this.state.rows = rows || [];
        } catch (error) {
            this.notification.add(
                error?.data?.message || error.message || "Failed to load catalog.",
                { type: "danger" },
            );
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }

    async toggleShowArchived() {
        this.state.showArchived = !this.state.showArchived;
        await this.refresh();
    }

    openCreate() {
        if (!this.canManage) {
            return;
        }
        this.state.editingId = null;
        this.state.form = this._emptyForm();
        if (this.state.hqVendor?.id) {
            this.state.form.shahtaj_vendor_id = String(this.state.hqVendor.id);
        }
        this.state.showForm = true;
    }

    openEdit(row) {
        if (!this.canManage || !row) {
            return;
        }
        const hqId = this.state.hqVendor?.id
            ? String(this.state.hqVendor.id)
            : "";
        let taxId = "";
        const taxIds = (row.taxes_id || []).map((id) => Number(id));
        const matchedTax = (this.state.taxes || []).find((tax) => taxIds.includes(Number(tax.id)));
        if (matchedTax) {
            taxId = String(matchedTax.id);
        }
        this.state.editingId = row.id;
        this.state.form = {
            name: row.name || "",
            price: row.standard_price || 0,
            shahtaj_sale_uom: row.shahtaj_sale_uom || "piece",
            shahtaj_kg_per_unit: row.shahtaj_kg_per_unit || 1,
            shahtaj_vendor_id: hqId,
            barcode: row.barcode || "",
            tax_id: taxId,
            track_inventory: true,
        };
        this.state.showForm = true;
    }

    closeForm() {
        this.state.showForm = false;
        this.state.editingId = null;
        this.state.form = this._emptyForm();
    }

    onSaleUomChange() {
        const defaults = { kg: 1, ton: 1000, litre: 1, piece: 1 };
        this.state.form.shahtaj_kg_per_unit = defaults[this.state.form.shahtaj_sale_uom] || 1;
    }

    _formVals() {
        const f = this.state.form;
        const price = parseFloat(f.price || 0);
        const vals = {
            name: (f.name || "").trim(),
            // One HQ price: Dist PO / vendor pricelist (Cost). Mirror to Sales
            // Price so Odoo is not left with a stale second number from HQ UI.
            standard_price: price,
            list_price: price,
            shahtaj_sale_uom: f.shahtaj_sale_uom || "piece",
            shahtaj_kg_per_unit: parseFloat(f.shahtaj_kg_per_unit || 1),
            barcode: (f.barcode || "").trim() || false,
            sale_ok: true,
            purchase_ok: true,
            is_storable: Boolean(f.track_inventory),
            type: "consu",
            invoice_policy: "order",
        };
        // Always HQ — backend also enforces this.
        const hqId = this.state.hqVendor?.id || f.shahtaj_vendor_id;
        vals.shahtaj_vendor_id = hqId ? parseInt(hqId, 10) : false;
        if (f.tax_id) {
            vals.taxes_id = [[6, 0, [parseInt(f.tax_id, 10)]]];
        } else {
            vals.taxes_id = [[5, 0, 0]];
        }
        return vals;
    }

    async submitForm() {
        if (!this.canManage || this.state.isLoading) {
            return;
        }
        const vals = this._formVals();
        if (!vals.name) {
            this.notification.add("Product name is required.", { type: "warning" });
            return;
        }
        if (Number.isNaN(vals.standard_price) || vals.standard_price < 0) {
            this.notification.add("Enter a valid price (0 or greater).", { type: "warning" });
            return;
        }
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            if (this.state.editingId) {
                await this.orm.write("product.template", [this.state.editingId], vals);
                this.notification.add("Product updated.", { type: "success" });
            } else {
                await this.orm.create(
                    "product.template",
                    [vals],
                    { context: { shahtaj_simple_product: true } },
                );
                this.notification.add("Product added to shared catalog.", { type: "success" });
            }
            this.closeForm();
            await this.refresh();
        } catch (error) {
            this.notification.add(
                error?.data?.message || error.message || "Save failed.",
                { type: "danger" },
            );
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }

    askArchive(row, activate) {
        if (!this.canManage || !row || this.state.isLoading) {
            return;
        }
        const label = activate ? "Restore" : "Archive";
        this.state.confirmModal = {
            isOpen: true,
            title: `${label} product`,
            message: `${label} "${row.name}" in the shared catalog?`,
            onConfirm: async () => {
                try {
                    await this._setActive(row.id, activate);
                } finally {
                    this.state.confirmModal.isOpen = false;
                }
            },
        };
    }

    closeConfirm() {
        this.state.confirmModal.isOpen = false;
    }

    openTaxCreate() {
        if (!this.canManage || this.state.isSavingTax) {
            return;
        }
        this.state.editingTaxId = null;
        this.state.taxForm = this._emptyTaxForm();
        this.state.showTaxForm = true;
    }

    openTaxEdit(tax) {
        if (!this.canManage || !tax) {
            return;
        }
        this.state.editingTaxId = tax.id;
        this.state.taxForm = {
            name: tax.name || "",
            amount: tax.amount || 0,
        };
        this.state.showTaxForm = true;
    }

    closeTaxForm() {
        this.state.showTaxForm = false;
        this.state.editingTaxId = null;
        this.state.taxForm = this._emptyTaxForm();
    }

    async saveTax() {
        if (!this.canManage || this.state.isSavingTax) {
            return;
        }
        const name = (this.state.taxForm.name || "").trim();
        if (!name) {
            this.notification.add("Tax name is required.", { type: "warning" });
            return;
        }
        const amount = parseFloat(this.state.taxForm.amount || 0);
        if (Number.isNaN(amount) || amount < 0) {
            this.notification.add("Enter a valid tax rate.", { type: "warning" });
            return;
        }
        this.state.isSavingTax = true;
        openPortalBusy(this);
        try {
            if (this.state.editingTaxId) {
                await this.orm.write("account.tax", [this.state.editingTaxId], {
                    name,
                    amount,
                });
                this.notification.add("Tax updated.", { type: "success" });
            } else {
                await this.orm.create("account.tax", [{
                    name,
                    amount,
                    type_tax_use: "sale",
                    amount_type: "percent",
                    active: true,
                }]);
                this.notification.add("Tax created.", { type: "success" });
            }
            this.closeTaxForm();
            await this.loadLookups();
        } catch (error) {
            this.notification.add(
                error?.data?.message || error.message || "Tax save failed.",
                { type: "danger" },
            );
        } finally {
            this.state.isSavingTax = false;
            releaseOwnerPortalBusy(this);
        }
    }

    askArchiveTax(tax) {
        if (!this.canManage || !tax || this.state.isSavingTax) {
            return;
        }
        this.state.confirmModal = {
            isOpen: true,
            title: "Archive tax",
            message: `Archive "${tax.name}"? Distributors will no longer pick this tax on new orders.`,
            onConfirm: async () => {
                try {
                    await this._archiveTax(tax.id);
                } finally {
                    this.state.confirmModal.isOpen = false;
                }
            },
        };
    }

    async _archiveTax(id) {
        this.state.isSavingTax = true;
        openPortalBusy(this);
        try {
            await this.orm.write("account.tax", [id], { active: false });
            this.notification.add("Tax archived.", { type: "success" });
            await this.loadLookups();
        } catch (error) {
            this.notification.add(
                error?.data?.message || error.message || "Tax archive failed.",
                { type: "danger" },
            );
        } finally {
            this.state.isSavingTax = false;
            releaseOwnerPortalBusy(this);
        }
    }

    async _setActive(id, active) {
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            await this.orm.write("product.template", [id], { active });
            this.notification.add(
                active ? "Product restored." : "Product archived.",
                { type: "success" },
            );
            await this.refresh();
        } catch (error) {
            this.notification.add(
                error?.data?.message || error.message || "Update failed.",
                { type: "danger" },
            );
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }
}
