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

export class HqFieldNetwork extends Component {
    static template = "shahtaj_oil.HqFieldNetwork";
    static components = { ConfirmModal };
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({
            isLoading: false,
            viewMode: "active",
            distributors: [],
            workers: [],
            totals: { workers: 0, bookers: 0, delivery_men: 0, online: 0 },
            search: "",
            distributorId: "all",
            role: "all",
            status: "active",
            selectedWorker: null,
            showForm: false,
            editingWorkerId: null,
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

    get isArchivedView() {
        return this.state.viewMode === "archived";
    }

    openArchivedView() {
        this.state.viewMode = "archived";
        this.state.status = "archived";
        this.state.selectedWorker = null;
        this.state.search = "";
    }

    closeArchivedView() {
        this.state.viewMode = "active";
        this.state.status = "active";
        this.state.selectedWorker = null;
        this.state.search = "";
    }

    get canMutate() {
        return canMutate();
    }

    get activeDistributors() {
        return (this.state.distributors || []).filter((dist) => dist.active);
    }

    _emptyForm() {
        const firstDist = (this.state && this.state.distributors || []).find((dist) => dist.active);
        return {
            distributorId: firstDist ? String(firstDist.id) : "",
            role: "order_booker",
            name: "",
            login: "",
            password: "",
            employee_code: "",
        };
    }

    get filteredWorkers() {
        const q = (this.state.search || "").trim().toLowerCase();
        const distId = this.state.distributorId;
        const role = this.state.role;
        const status = this.state.status;
        return (this.state.workers || []).filter((row) => {
            if (distId !== "all" && String(row.company_id) !== String(distId)) {
                return false;
            }
            if (role !== "all" && row.role_key !== role) {
                return false;
            }
            if (status === "active" && !row.active) {
                return false;
            }
            if (status === "archived" && row.active) {
                return false;
            }
            if (status === "online" && !(row.active && row.status === "online")) {
                return false;
            }
            if (!q) {
                return true;
            }
            const hay = [
                row.name,
                row.login,
                row.employee_code,
                row.company_name,
                row.company_code,
                row.role,
            ].join(" ").toLowerCase();
            return hay.includes(q);
        });
    }

    get groupedRows() {
        const groups = [];
        const byCompany = new Map();
        for (const dist of this.state.distributors || []) {
            if (this.state.distributorId !== "all" && String(dist.id) !== String(this.state.distributorId)) {
                continue;
            }
            const group = {
                id: dist.id,
                name: dist.name,
                code: dist.code,
                active: dist.active,
                booker_count: dist.booker_count,
                dm_count: dist.dm_count,
                workers: [],
            };
            byCompany.set(dist.id, group);
            groups.push(group);
        }
        for (const worker of this.filteredWorkers) {
            const group = byCompany.get(worker.company_id);
            if (group) {
                group.workers.push(worker);
            }
        }
        return groups.filter((group) => group.workers.length || this.state.distributorId !== "all" || !(this.state.search || "").trim());
    }

    get shownCount() {
        return this.filteredWorkers.length;
    }

    get archivedCount() {
        return (this.state.workers || []).filter((row) => !row.active).length;
    }

    distributorLabel(dist) {
        const code = dist.code ? ` · ${dist.code}` : "";
        return `${dist.name}${code}`;
    }

    distColor(companyId) {
        const palette = DIST_BADGE_COLORS;
        const index = Math.abs(Number(companyId) || 0) % palette.length;
        return palette[index];
    }

    distBadgeStyle(companyId) {
        const color = this.distColor(companyId);
        return `background-color: ${color.bg}; color: ${color.fg};`;
    }

    distGroupStyle(companyId) {
        const color = this.distColor(companyId);
        return `background-color: ${color.bg}14; border-left: 4px solid ${color.bg};`;
    }

    statusClass(status) {
        if (status === "online") {
            return "text-success";
        }
        if (status === "away") {
            return "text-warning";
        }
        return "text-muted";
    }

    openWorker(worker) {
        this.state.selectedWorker = worker;
    }

    closeWorker() {
        this.state.selectedWorker = null;
    }

    openCreateForm() {
        if (!this.canMutate) {
            return;
        }
        this.state.editingWorkerId = null;
        this.state.form = this._emptyForm();
        if (this.state.distributorId !== "all") {
            const selected = this.activeDistributors.find(
                (dist) => String(dist.id) === String(this.state.distributorId),
            );
            if (selected) {
                this.state.form.distributorId = String(selected.id);
            }
        }
        this.state.showForm = true;
    }

    openEditForm(worker) {
        if (!this.canMutate || !worker) {
            return;
        }
        this.state.editingWorkerId = worker.id;
        this.state.form = {
            distributorId: String(worker.company_id || ""),
            role: worker.role_key || "order_booker",
            name: worker.name || "",
            login: worker.login || "",
            password: "",
            employee_code: worker.employee_code || "",
        };
        this.state.showForm = true;
    }

    closeForm() {
        this.state.showForm = false;
        this.state.editingWorkerId = null;
        this.state.form = this._emptyForm();
    }

    closeConfirm() {
        this.state.confirmModal.isOpen = false;
        this.state.confirmModal.onConfirm = null;
    }

    loginTakenLocally(login, excludeId = null) {
        const key = (login || "").trim().toLowerCase();
        if (!key) {
            return false;
        }
        return (this.state.workers || []).some(
            (row) => row.id !== excludeId && (row.login || "").trim().toLowerCase() === key,
        );
    }

    async submitForm() {
        if (this.state.editingWorkerId) {
            await this.submitEdit();
            return;
        }
        await this.submitCreate();
    }

    async submitCreate() {
        if (!this.canMutate || this.state.isLoading) {
            return;
        }
        const form = this.state.form;
        const name = (form.name || "").trim();
        const login = (form.login || "").trim();
        const password = form.password || "";
        if (!form.distributorId) {
            this.notification.add("Choose the distributor this field staff member belongs to.", { type: "danger" });
            return;
        }
        if (!name || !login || !password) {
            this.notification.add("Name, login, and password are required.", { type: "danger" });
            return;
        }
        if (this.loginTakenLocally(login)) {
            this.notification.add(`Login "${login}" is already used.`, { type: "danger" });
            return;
        }
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            await this.orm.call("res.company", "shahtaj_hq_create_field_worker", [{
                distributor_id: Number(form.distributorId),
                role: form.role,
                name,
                login,
                password,
                employee_code: (form.employee_code || "").trim(),
            }]);
            this.closeForm();
            this.notification.add("Field staff member created.", { type: "success" });
            await this.refresh();
        } catch (error) {
            this.notification.add(error.data?.message || error.message || "Could not create field staff.", { type: "danger" });
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }

    async submitEdit() {
        if (!this.canMutate || this.state.isLoading || !this.state.editingWorkerId) {
            return;
        }
        const form = this.state.form;
        const name = (form.name || "").trim();
        const login = (form.login || "").trim();
        if (!form.distributorId) {
            this.notification.add("Choose the distributor this field staff member belongs to.", { type: "danger" });
            return;
        }
        if (!name || !login) {
            this.notification.add("Name and login are required.", { type: "danger" });
            return;
        }
        if (this.loginTakenLocally(login, this.state.editingWorkerId)) {
            this.notification.add(`Login "${login}" is already used.`, { type: "danger" });
            return;
        }
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            await this.orm.call("res.users", "shahtaj_hq_update_field_worker", [
                this.state.editingWorkerId,
                {
                    distributor_id: Number(form.distributorId),
                    name,
                    login,
                    password: form.password || "",
                    employee_code: (form.employee_code || "").trim(),
                },
            ]);
            this.closeForm();
            this.notification.add("Field staff member updated.", { type: "success" });
            await this.refresh();
        } catch (error) {
            this.notification.add(error.data?.message || error.message || "Could not update field staff.", { type: "danger" });
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }

    askArchive(worker) {
        if (!this.canMutate || !worker) {
            return;
        }
        this.state.confirmModal = {
            isOpen: true,
            title: "Archive Field Staff",
            message: `Archive ${worker.name}? They will not be able to log in.`,
            confirmLabel: "Archive",
            confirmClass: "btn btn-danger ms-2 fw-bold px-4",
            onConfirm: () => this.setWorkerActive(worker, false),
        };
    }

    askRestore(worker) {
        if (!this.canMutate || !worker) {
            return;
        }
        this.state.confirmModal = {
            isOpen: true,
            title: "Restore Field Staff",
            message: `Restore ${worker.name}? They will regain access.`,
            confirmLabel: "Restore",
            confirmClass: "btn btn-success ms-2 fw-bold px-4",
            onConfirm: () => this.setWorkerActive(worker, true),
        };
    }

    async setWorkerActive(worker, active) {
        this.closeConfirm();
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            await this.orm.call("res.users", "shahtaj_hq_set_field_worker_active", [worker.id, active]);
            this.notification.add(active ? "Field staff member restored." : "Field staff member archived.", { type: "success" });
            await this.refresh();
        } catch (error) {
            this.notification.add(error.data?.message || error.message || "Could not update field staff.", { type: "danger" });
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }

    async refresh() {
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            const data = await this.orm.call("res.company", "shahtaj_hq_field_network", []);
            this.state.distributors = data.distributors || [];
            this.state.workers = data.workers || [];
            this.state.totals = Object.assign(
                { workers: 0, bookers: 0, delivery_men: 0, online: 0 },
                data.totals || {},
            );
            if (this.state.selectedWorker) {
                this.state.selectedWorker = (this.state.workers || []).find(
                    (row) => row.id === this.state.selectedWorker.id,
                ) || null;
            }
        } catch (error) {
            this.notification.add(error.message || "Could not load field network.", { type: "danger" });
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }
}
