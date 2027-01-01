/** @odoo-module **/

import { Component, useState, onWillStart, onWillDestroy } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { ConfirmModal } from "../confirm_modal";
import { canMutate, openPortalBusy, releaseOwnerPortalBusy } from "../../shahtaj_access";

const DIST_BADGE_COLORS = [
    { bg: "#5d7386", fg: "#ffffff" },
    { bg: "#62786c", fg: "#ffffff" },
    { bg: "#74687a", fg: "#ffffff" },
    { bg: "#7a6d64", fg: "#ffffff" },
    { bg: "#5d7678", fg: "#ffffff" },
    { bg: "#687484", fg: "#ffffff" },
    { bg: "#6e6874", fg: "#ffffff" },
    { bg: "#6a7264", fg: "#ffffff" },
];

const TARGET_TYPES = [
    { key: "collective_qty", label: "Collective Quantity" },
    { key: "collective_weight", label: "Collective Weight" },
    { key: "product_bundle", label: "Combined Product Targets" },
];

export class HqFieldTargets extends Component {
    static template = "shahtaj_oil.HqFieldTargets";
    static components = { ConfirmModal };
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({
            isLoading: false,
            distributorId: "all",
            status: "active",
            search: "",
            distributors: [],
            bookers: [],
            products: [],
            targets: [],
            showForm: false,
            editingId: null,
            form: this._emptyForm(),
            confirmModal: {
                isOpen: false,
                title: "",
                message: "",
                confirmLabel: "Confirm",
                confirmClass: "btn btn-danger ms-2 fw-bold px-4",
                onConfirm: null,
            },
        });
        onWillStart(() => this.refresh());
        onWillDestroy(() => releaseOwnerPortalBusy(this));
    }

    get canMutate() {
        return canMutate();
    }

    get targetTypes() {
        return TARGET_TYPES;
    }

    get activeDistributors() {
        return (this.state.distributors || []).filter((dist) => dist.active);
    }

    get formBookers() {
        const distId = this.state.form.distributorId;
        return (this.state.bookers || []).filter((booker) => !distId || String(booker.company_id) === String(distId));
    }

    get filteredTargets() {
        const q = (this.state.search || "").trim().toLowerCase();
        const distId = this.state.distributorId;
        const status = this.state.status;
        return (this.state.targets || []).filter((row) => {
            if (distId !== "all" && String(row.company_id) !== String(distId)) {
                return false;
            }
            if (status === "active" && !row.active) {
                return false;
            }
            if (status === "archived" && row.active) {
                return false;
            }
            if (!q) {
                return true;
            }
            return [row.name, row.booker_name, row.company_name, row.company_code, row.target_type]
                .join(" ")
                .toLowerCase()
                .includes(q);
        });
    }

    get groupedTargets() {
        const groups = [];
        const byCompany = new Map();
        for (const dist of this.state.distributors || []) {
            if (this.state.distributorId !== "all" && String(dist.id) !== String(this.state.distributorId)) {
                continue;
            }
            const group = { id: dist.id, name: dist.name, code: dist.code, targets: [] };
            byCompany.set(dist.id, group);
            groups.push(group);
        }
        for (const target of this.filteredTargets) {
            const group = byCompany.get(target.company_id);
            if (group) {
                group.targets.push(target);
            }
        }
        return groups.filter((group) => group.targets.length);
    }

    _emptyForm() {
        const firstDist = (this.state && this.state.distributors || []).find((dist) => dist.active);
        return {
            distributorId: firstDist ? String(firstDist.id) : "",
            bookerId: "",
            dateStart: "",
            dateEnd: "",
            targetType: "collective_qty",
            targetValue: "",
            weightUom: "kg",
            active: true,
            lines: [{ productId: "", measureType: "qty", targetValue: "", weightUom: "kg" }],
        };
    }

    distributorLabel(dist) {
        const code = dist.code ? ` · ${dist.code}` : "";
        return `${dist.name}${code}`;
    }

    get editingDistributorLabel() {
        const dist = (this.state.distributors || []).find(
            (row) => String(row.id) === String(this.state.form.distributorId),
        );
        return dist ? this.distributorLabel(dist) : (this.state.form.companyName || "");
    }

    get editingBookerLabel() {
        const booker = (this.state.bookers || []).find(
            (row) => String(row.id) === String(this.state.form.bookerId),
        );
        return booker ? booker.name : (this.state.form.bookerName || "");
    }

    distBadgeStyle(companyId) {
        const palette = DIST_BADGE_COLORS;
        const color = palette[Math.abs(Number(companyId) || 0) % palette.length];
        return `background-color: ${color.bg}; color: ${color.fg};`;
    }

    distGroupStyle(companyId) {
        const palette = DIST_BADGE_COLORS;
        const color = palette[Math.abs(Number(companyId) || 0) % palette.length];
        return `background-color: ${color.bg}14; border-left: 4px solid ${color.bg};`;
    }

    typeLabel(key) {
        const found = TARGET_TYPES.find((item) => item.key === key);
        return found ? found.label : key;
    }

    async refresh() {
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            const data = await this.orm.call("res.company", "shahtaj_hq_field_targets", []);
            this.state.distributors = data.distributors || [];
            this.state.bookers = data.bookers || [];
            this.state.products = data.products || [];
            this.state.targets = data.targets || [];
        } catch (error) {
            this.notification.add(error.data?.message || error.message || "Could not load field targets.", { type: "danger" });
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }

    openCreateForm() {
        if (!this.canMutate) {
            return;
        }
        this.state.editingId = null;
        this.state.form = this._emptyForm();
        if (this.state.distributorId !== "all") {
            this.state.form.distributorId = String(this.state.distributorId);
        }
        const bookers = this.formBookers;
        if (bookers.length) {
            this.state.form.bookerId = String(bookers[0].id);
        }
        this.state.showForm = true;
    }

    openEditForm(target) {
        if (!this.canMutate || !target) {
            return;
        }
        this.state.editingId = target.id;
        this.state.form = {
            distributorId: String(target.company_id || ""),
            bookerId: String(target.booker_id || ""),
            bookerName: target.booker_name || "",
            companyName: target.company_name || "",
            dateStart: target.date_start || "",
            dateEnd: target.date_end || "",
            targetType: target.target_type || "collective_qty",
            targetValue: target.target_value || "",
            weightUom: target.target_weight_uom || "kg",
            active: !!target.active,
            lines: (target.lines || []).map((line) => ({
                productId: String(line.product_id || ""),
                measureType: line.measure_type || "qty",
                targetValue: line.target_value || "",
                weightUom: line.target_weight_uom || "kg",
            })),
        };
        if (!this.state.form.lines.length) {
            this.state.form.lines = [{ productId: "", measureType: "qty", targetValue: "", weightUom: "kg" }];
        }
        this.state.showForm = true;
    }

    closeForm() {
        this.state.showForm = false;
        this.state.editingId = null;
        this.state.form = this._emptyForm();
    }

    onFormDistributorChange() {
        const bookers = this.formBookers;
        this.state.form.bookerId = bookers.length ? String(bookers[0].id) : "";
    }

    addLine() {
        this.state.form.lines.push({ productId: "", measureType: "qty", targetValue: "", weightUom: this.state.form.weightUom || "kg" });
    }

    removeLine(index) {
        this.state.form.lines.splice(index, 1);
        if (!this.state.form.lines.length) {
            this.addLine();
        }
    }

    async submitForm() {
        if (!this.canMutate || this.state.isLoading) {
            return;
        }
        const form = this.state.form;
        if (!form.bookerId || !form.dateStart || !form.dateEnd || !form.targetType) {
            this.notification.add("Order booker, dates, and target type are required.", { type: "danger" });
            return;
        }
        const lines = (form.lines || []).filter((line) => line.productId);
        if (!lines.length) {
            this.notification.add("Add at least one product.", { type: "danger" });
            return;
        }
        if (form.targetType !== "product_bundle" && !(Number(form.targetValue) > 0)) {
            this.notification.add("Enter a target value greater than zero.", { type: "danger" });
            return;
        }
        if (form.targetType === "product_bundle" && lines.some((line) => !(Number(line.targetValue) > 0))) {
            this.notification.add("Each product line needs a target value greater than zero.", { type: "danger" });
            return;
        }
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            const editing = Boolean(this.state.editingId);
            await this.orm.call("res.company", "shahtaj_hq_save_field_target", [{
                id: this.state.editingId || false,
                booker_id: Number(form.bookerId),
                date_start: form.dateStart,
                date_end: form.dateEnd,
                target_type: form.targetType,
                target_value: form.targetValue,
                target_weight_uom: form.weightUom || "kg",
                active: !!form.active,
                lines: lines.map((line) => ({
                    product_id: Number(line.productId),
                    measure_type: line.measureType || "qty",
                    target_value: line.targetValue,
                    target_weight_uom: line.weightUom || form.weightUom || "kg",
                })),
            }]);
            this.closeForm();
            this.notification.add(editing ? "Target updated." : "Target saved.", { type: "success" });
            await this.refresh();
        } catch (error) {
            this.notification.add(error.data?.message || error.message || "Could not save target.", { type: "danger" });
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }

    askArchive(target) {
        this.state.confirmModal = {
            isOpen: true,
            title: "Archive Target",
            message: `Archive the target for ${target.booker_name}?`,
            confirmLabel: "Archive",
            confirmClass: "btn btn-danger ms-2 fw-bold px-4",
            onConfirm: () => this.setTargetActive(target, false),
        };
    }

    askRestore(target) {
        this.state.confirmModal = {
            isOpen: true,
            title: "Restore Target",
            message: `Restore the target for ${target.booker_name}?`,
            confirmLabel: "Restore",
            confirmClass: "btn btn-success ms-2 fw-bold px-4",
            onConfirm: () => this.setTargetActive(target, true),
        };
    }

    closeConfirm() {
        this.state.confirmModal.isOpen = false;
        this.state.confirmModal.onConfirm = null;
    }

    async setTargetActive(target, active) {
        this.closeConfirm();
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            await this.orm.call("res.company", "shahtaj_hq_set_field_target_active", [target.id, active]);
            this.notification.add(active ? "Target restored." : "Target archived.", { type: "success" });
            await this.refresh();
        } catch (error) {
            this.notification.add(error.data?.message || error.message || "Could not update target.", { type: "danger" });
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }
}
