/** @odoo-module **/

import { Component, useState, onWillStart, onWillDestroy, onWillUpdateProps } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { openPortalBusy, releaseOwnerPortalBusy } from "../../shahtaj_access";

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

export class HqFieldPerformance extends Component {
    static template = "shahtaj_oil.HqFieldPerformance";
    static props = {
        requestedSubTab: { type: String, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        const today = new Date();
        this.todayStr = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
        this.state = useState({
            isLoading: false,
            date: this.todayStr,
            distributorId: "all",
            search: "",
            roleTab: this.props.requestedSubTab === "dm_performance" ? "delivery_man" : "order_booker",
            distributors: [],
            rows: [],
            totals: {},
            selected: null,
            detail: null,
        });
        onWillStart(() => this.refresh());
        onWillUpdateProps((nextProps) => {
            const nextRole = nextProps.requestedSubTab === "dm_performance" ? "delivery_man" : "order_booker";
            if (nextRole !== this.state.roleTab) {
                this.state.roleTab = nextRole;
                this.state.selected = null;
                this.state.detail = null;
                this.refresh();
            }
        });
        onWillDestroy(() => releaseOwnerPortalBusy(this));
    }

    get isBookerTab() {
        return this.state.roleTab !== "delivery_man";
    }

    get filteredRows() {
        const q = (this.state.search || "").trim().toLowerCase();
        const distId = this.state.distributorId;
        return (this.state.rows || []).filter((row) => {
            if (distId !== "all" && String(row.company_id) !== String(distId)) {
                return false;
            }
            if (!q) {
                return true;
            }
            return [row.name, row.login, row.employee_code, row.company_name, row.company_code]
                .join(" ")
                .toLowerCase()
                .includes(q);
        });
    }

    get groupedRows() {
        const groups = [];
        const byCompany = new Map();
        for (const dist of this.state.distributors || []) {
            if (this.state.distributorId !== "all" && String(dist.id) !== String(this.state.distributorId)) {
                continue;
            }
            const group = { id: dist.id, name: dist.name, code: dist.code, rows: [] };
            byCompany.set(dist.id, group);
            groups.push(group);
        }
        for (const row of this.filteredRows) {
            const group = byCompany.get(row.company_id);
            if (group) {
                group.rows.push(row);
            }
        }
        return groups.filter((group) => group.rows.length);
    }

    distributorLabel(dist) {
        const code = dist.code ? ` · ${dist.code}` : "";
        return `${dist.name}${code}`;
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

    setRoleTab(role) {
        this.state.roleTab = role;
        this.state.selected = null;
        this.state.detail = null;
        this.refresh();
    }

    async refresh() {
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            const companyId = this.state.distributorId === "all" ? false : Number(this.state.distributorId);
            const method = this.isBookerTab ? "shahtaj_hq_booker_performance" : "shahtaj_hq_dm_performance";
            const data = await this.orm.call("res.company", method, [], {
                ops_date: this.state.date || this.todayStr,
                company_id: companyId || false,
            });
            this.state.distributors = data.distributors || [];
            this.state.rows = data.rows || [];
            this.state.totals = data.totals || {};
            if (data.date) {
                this.state.date = data.date;
            }
        } catch (error) {
            this.notification.add(error.data?.message || error.message || "Could not load field performance.", { type: "danger" });
            this.state.rows = [];
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }

    async openRow(row) {
        this.state.selected = row;
        this.state.detail = null;
        this.state.isLoading = true;
        openPortalBusy(this);
        try {
            const method = this.isBookerTab ? "shahtaj_hq_booker_day_detail" : "shahtaj_hq_dm_day_detail";
            this.state.detail = await this.orm.call("res.company", method, [row.id], {
                ops_date: this.state.date || this.todayStr,
            });
        } catch (error) {
            this.notification.add(error.data?.message || error.message || "Could not load field staff detail.", { type: "danger" });
        } finally {
            this.state.isLoading = false;
            releaseOwnerPortalBusy(this);
        }
    }

    closeDetail() {
        this.state.selected = null;
        this.state.detail = null;
    }
}
