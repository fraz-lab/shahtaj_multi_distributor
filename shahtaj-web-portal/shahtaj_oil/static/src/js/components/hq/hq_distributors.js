/** @odoo-module **/

import { Component, useState, onWillStart, onWillDestroy } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { ConfirmModal } from "../confirm_modal";
import { canMutate, openPortalBusy, releaseOwnerPortalBusy } from "../../shahtaj_access";

export class HqDistributors extends Component {
    static template = "shahtaj_oil.HqDistributors";
    static components = { ConfirmModal };
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({
            isLoading: false,
            rows: [],
            search: "",
            showForm: false,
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

    get filteredRows() {
        const q = (this.state.search || "").trim().toLowerCase();
        if (!q) {
            return this.state.rows;
        }
        return this.state.rows.filter((row) => {
            const hay = [
                row.name,
                row.code,
                row.phone,
                row.email,
                row.admin_login,
                row.admin_name,
            ].join(" ").toLowerCase();
            return hay.includes(q);
        });
    }

    _emptyForm() {
        return {
            name: "",
            code: "",
            phone: "",
            email: "",
            admin_name: "",
            admin_login: "",
            admin_password: "",
            use_custom_frontend: true,
        };
    }

    async refresh() {
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            const rows = await this.orm.call(
                "res.company",
                "shahtaj_hq_list_distributors",
                [],
            );
            this.state.rows = rows || [];
        } catch (error) {
            this.notification.add(
                error?.data?.message || error.message || "Failed to load distributors.",
                { type: "danger" },
            );
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }

    openCreateForm() {
        if (!this.canMutate) {
            return;
        }
        this.state.form = this._emptyForm();
        this.state.showForm = true;
    }

    closeForm() {
        this.state.showForm = false;
        this.state.form = this._emptyForm();
    }

    async submitCreate() {
        if (!this.canMutate || this.state.isLoading) {
            return;
        }
        const f = this.state.form;
        if (!(f.name || "").trim() || !(f.admin_name || "").trim()
            || !(f.admin_login || "").trim() || !(f.admin_password || "").trim()) {
            this.notification.add(
                "Company name, admin name, login, and password are required.",
                { type: "warning" },
            );
            return;
        }
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            const res = await this.orm.call(
                "res.company",
                "shahtaj_hq_create_distributor",
                [{
                    name: f.name,
                    code: f.code,
                    phone: f.phone,
                    email: f.email,
                    admin_name: f.admin_name,
                    admin_login: f.admin_login,
                    admin_password: f.admin_password,
                    use_custom_frontend: Boolean(f.use_custom_frontend),
                }],
            );
            this.notification.add(
                `Distributor "${res.company_name}" created. Admin login: ${res.admin_login}`,
                { type: "success" },
            );
            this.closeForm();
            await this.refresh();
        } catch (error) {
            this.notification.add(
                error?.data?.message || error.message || "Create failed.",
                { type: "danger" },
            );
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }

    async askManage(row, mode) {
        if (!this.canMutate || !row?.id || this.state.isLoading) {
            return;
        }
        let impact = {};
        if (mode !== "restore") {
            try {
                impact = await this.orm.call(
                    "res.company",
                    "shahtaj_hq_distributor_impact",
                    [row.id],
                );
            } catch (error) {
                this.notification.add(
                    error?.data?.message || error.message || "Could not load impact.",
                    { type: "danger" },
                );
                return;
            }
        }
        const actionLabel = mode === "delete"
            ? "Permanently delete"
            : (mode === "restore" ? "Restore" : "Archive");
        const lines = [
            `${actionLabel} distributor "${row.name}"?`,
            impact.warning_message || "",
            mode === "delete"
                ? "Permanent delete cannot be undone."
                : (mode === "restore"
                    ? "Restore reactivates the Dist company and its staff so they can log in again."
                    : "Archive hides the Dist. You can restore it later."),
        ].filter(Boolean);
        this.state.confirmModal = {
            isOpen: true,
            title: actionLabel,
            message: lines.join("\n\n"),
            confirmLabel: actionLabel,
            confirmClass: mode === "delete"
                ? "btn btn-danger ms-2 fw-bold px-4"
                : (mode === "restore"
                    ? "btn btn-success ms-2 fw-bold px-4"
                    : "btn btn-warning ms-2 fw-bold px-4"),
            onConfirm: async () => {
                try {
                    await this._runManage(row.id, mode);
                } finally {
                    this.state.confirmModal.isOpen = false;
                }
            },
        };
    }

    closeConfirm() {
        this.state.confirmModal.isOpen = false;
    }

    async _runManage(companyId, mode) {
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            const res = await this.orm.call(
                "res.company",
                "shahtaj_hq_manage_distributor",
                [companyId, mode],
            );
            const doneLabel = mode === "delete"
                ? "permanently deleted"
                : (mode === "restore" ? "restored" : "archived");
            this.notification.add(
                `Distributor "${res.company_name}" ${doneLabel}.`,
                { type: "success" },
            );
            await this.refresh();
        } catch (error) {
            this.notification.add(
                error?.data?.message || error.message || "Action failed.",
                { type: "danger" },
            );
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }
}
