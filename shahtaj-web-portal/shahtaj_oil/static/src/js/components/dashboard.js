/** @odoo-module **/

import { Component, useState, onWillStart, onMounted, onWillUnmount, useRef, useEffect } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { registry } from "@web/core/registry";
import { loadBundle, loadJS } from "@web/core/assets";
import { user } from "@web/core/user";
import { session } from "@web/session";
import { imageUrl } from "@web/core/utils/urls";
import {
    canMutate,
    canSee,
    canSeeCard,
    defaultDeliveriesSub,
    defaultHome,
    defaultStaffRole,
    firstAllowedSub,
    hasFinancialAccess,
    isManufacturerPortal,
    loadPortalAccess,
    portalTitle,
    resetPortalBusy,
    showPrices,
} from "../shahtaj_access";
import { cachedRead } from "../shahtaj_read_cache";
import { StaffManagement } from "./staff_management";
import { OperationsTracking } from "./operations/operations_tracking";
import { DeliveryManPerformance } from "./delivery_man_performance";
import { TerritoryRoutes } from "./territory/territory_routes";
import { WarehouseInventory } from "./warehouse_inventory";
import { FinancialsInvoicing } from "./financials/financials_invoicing";
import { PortalSettings } from "./settings"
import { SchedulesTargets } from "./schedules_targets";
import { BankTransactions } from "./bank_transactions";
import { Accounting } from "./accounting";
import { FieldReports } from "./field_reports";
import { ConfirmModal } from "./confirm_modal";
import { HqDistributors } from "./hq/hq_distributors";
import { HqCatalog } from "./hq/hq_catalog";
import { HqFieldNetwork } from "./hq/hq_field_network";
import { HqFieldPerformance } from "./hq/hq_field_performance";
import { HqFieldTargets } from "./hq/hq_field_targets";
import { HqReports } from "./hq/hq_reports";

export class ShahtajDashboard extends Component {
    static components = { StaffManagement, OperationsTracking, DeliveryManPerformance, TerritoryRoutes, WarehouseInventory, FinancialsInvoicing, PortalSettings, SchedulesTargets, BankTransactions, Accounting, FieldReports, ConfirmModal, HqDistributors, HqCatalog, HqFieldNetwork, HqFieldPerformance, HqFieldTargets, HqReports }; 

    setup() {
        this.orm = useService("orm");
        this.cashChartRef = useRef("cashChart");
        this.cashChart = null;
        this._cashChartToken = 0;
        this._cashChartResizeBound = false;
        this._onCashChartResize = null;
        this._kpiLoadToken = 0;
        this._navToken = 0;
        const today = new Date();
        this.todayStr = this._formatDate(today);

        this.state = useState({
            activeTab: 'overview', // Default to the new Master Overview
            activeSubTab: '',
            renderedTab: 'overview',
            renderedSubTab: '',
            staffRole: 'order_booker',
            deliveriesSubTab: '',
            checkinPurpose: 'all',
            checkinRole: 'all',
            checkinDate: '',
            shopStatus: 'all',
            shopRegisteredOn: '',
            shopRegistrar: 'all',
            openShopId: false,
            openShopNonce: 0,
            staffStatus: 'all',
            stockStatus: 'all',
            orderDate: '',
            dispatchDate: '',
            dmDate: '',
            dmFieldState: 'all',
            dmState: 'all',
            invoiceStatus: 'all',
            cashDirection: 'all',
            cashDateFrom: '',
            cashDateTo: '', 
            isSidebarOpen: false, 
            isSwitchingTab: false,
            isSidebarLocked: false,
            isLoadingKpis: false,
            isLoadingOps: false,
            isLoadingCash: false,
            cashRangeDays: 30,
            shopRegDate: this.todayStr,
            opsDate: this.todayStr,
            // Master KPI State
            kpis: {
                totalZones: 0,
                totalRoutes: 0,
                totalShops: 0,
                pendingShops: 0,
                shopsRegisteredByOb: 0,
                totalBookers: 0,
                onlineBookers: 0,
                todayCheckins: 0,
                dmShopVisits: 0,
                todayOrders: 0,
                todayDeliveries: 0,
                todayInTransit: 0,
                todayDelivered: 0,
                pendingDeliveries: 0,
                totalDeliveryMen: 0,
                onlineDeliveryMen: 0,
                dmJobsToday: 0,
                dmJobsActive: 0,
                dmInTransit: 0,
                ordersToDispatch: 0,
                totalProducts: 0,
                outOfStockProducts: 0,
                activeSchedules: 0,
                activeTargets: 0,
                totalOrders: 0,
                toInvoice: 0,
                openInvoices: 0,
                creditNotes: 0,
                vendorBills: 0,
                cashIn: 0,
                cashOut: 0,
                netCash: 0,
                stillOwed: 0,
                cashTrend: { labels: [], days: [], cashIn: [], cashOut: [] },
            },
            hqStats: {
                distributor_active: 0,
                distributor_archived: 0,
                product_count: 0,
                ops_date: this.todayStr,
                shops_total: 0,
                shops_by_distributor: [],
                orders_total: 0,
                orders_by_distributor: [],
                field_worker_count: 0,
                field_booker_count: 0,
                field_dm_count: 0,
            },
            // Tracks which accordion menus are currently expanded
            expandedMenus: {
                field_network: false,
                territory: false,
                warehouse: false,
                operations: false,
                financials: false,
                schedules: false,
                reports: false,
                accounting: false,
            },
            companyLogoSrc: false,
            appName: "Shahtaj Oil",
            appVersion: "",
        });
        // Global Event listnere to sync child component tab switches with the main dashboard state
        window.addEventListener('shahtaj-dashboard-switch', (ev) => {
            const detail = ev.detail || {};
            if (detail.staffRole) {
                this.state.staffRole = detail.staffRole;
            }
            if (detail.deliveriesSubTab) {
                this.state.deliveriesSubTab = detail.deliveriesSubTab;
            }
            const filters = {};
            if (detail.checkinPurpose || detail.checkinRole || detail.checkinDate) {
                filters.checkinPurpose = detail.checkinPurpose || 'all';
                filters.checkinRole = detail.checkinRole || 'all';
                filters.checkinDate = detail.checkinDate || '';
            }
            if (detail.orderDate !== undefined) {
                filters.orderDate = detail.orderDate || '';
            }
            if (detail.dispatchDate !== undefined) {
                filters.dispatchDate = detail.dispatchDate || '';
            }
            if (detail.dmDate !== undefined) {
                filters.dmDate = detail.dmDate || '';
            }
            if (detail.dmFieldState !== undefined) {
                filters.dmFieldState = detail.dmFieldState || 'all';
            }
            if (detail.dmState !== undefined) {
                filters.dmState = detail.dmState || 'all';
            }
            const shopId = detail.shopId ? parseInt(detail.shopId, 10) : false;
            if (shopId) {
                this.state.openShopId = shopId;
                this.state.openShopNonce += 1;
            }
            this.switchTab(detail.tab, detail.subTab, {
                filters,
                forceBusy: !!(detail.forceBusy || shopId),
            });
        });
        this._onCompanyLogo = (ev) => {
            this.state.companyLogoSrc = ev.detail?.logo || false;
        };
        window.addEventListener("shahtaj-company-logo", this._onCompanyLogo);
        onWillStart(async () => {
            await Promise.all([
                loadPortalAccess(),
                this.loadPortalChrome(),
            ]);
            this.state.staffRole = defaultStaffRole();
            this.state.deliveriesSubTab = defaultDeliveriesSub();
        });
        onMounted(() => {
            if (this.isManufacturer) {
                this.fetchHqStats();
                return;
            }
            if (this.canSeeCard("financials")) {
                this.ensureChartJs();
            }
            this.fetchMasterKPIs();
        });
        useEffect(
            () => {
                this.renderCashChart();
            },
            () => [
                this.state.activeTab,
                this.state.isSwitchingTab,
                this._cashTrendKey(),
            ]
        );
        this._cursorX = null;
        this._cursorY = null;
        this._cursorHold = null;
        this._cursorReleaseArmed = false;
        this._sawPortalBusy = false;
        this._onCursorPointerMove = (ev) => {
            this._cursorX = ev.clientX;
            this._cursorY = ev.clientY;
            if (this._cursorHold && ev.target !== this._cursorHold) {
                this._cursorHold.style.removeProperty("cursor");
                this._cursorHold = null;
            }
            if (!this._cursorReleaseArmed || this.portalWaitCursor) {
                return;
            }
            this._cursorReleaseArmed = false;
            const style = document.getElementById("so-portal-cursor");
            if (style) {
                style.textContent = "";
            }
        };
        window.addEventListener("pointermove", this._onCursorPointerMove, true);
        useEffect(
            () => {
                if (this.portalWaitCursor) {
                    this._sawPortalBusy = true;
                    this._applyPortalCursor(true);
                    return;
                }
                if (!this._sawPortalBusy) {
                    return;
                }
                this._applyPortalCursor(false);
                const frame = requestAnimationFrame(() => {
                    if (!this.portalWaitCursor) {
                        this._cursorReleaseArmed = true;
                    }
                });
                return () => cancelAnimationFrame(frame);
            },
            () => [this.portalWaitCursor]
        );
        this._onPortalBusy = (ev) => {
            this.state.isSidebarLocked = Boolean(ev.detail?.busy);
        };
        window.addEventListener("shahtaj-portal-busy", this._onPortalBusy);
        onWillUnmount(() => {
            window.removeEventListener("shahtaj-company-logo", this._onCompanyLogo);
            window.removeEventListener("shahtaj-portal-busy", this._onPortalBusy);
            window.removeEventListener("pointermove", this._onCursorPointerMove, true);
            if (this._cursorHold) {
                this._cursorHold.style.removeProperty("cursor");
                this._cursorHold = null;
            }
            document.getElementById("so-portal-cursor")?.remove();
            resetPortalBusy();
            this.destroyCashChart();
        });
        
    }

    _formatDate(d) {
        const year = d.getFullYear();
        const month = String(d.getMonth() + 1).padStart(2, '0');
        const day = String(d.getDate()).padStart(2, '0');
        return `${year}-${month}-${day}`;
    }

    _getCashDateRange() {
        const days = this.state.cashRangeDays || 30;
        const to = new Date();
        const from = new Date(to.getFullYear(), to.getMonth(), to.getDate() - (days - 1));
        return { from: this._formatDate(from), to: this._formatDate(to) };
    }

    _cashTrendKey() {
        const trend = this.state.kpis.cashTrend || {};
        return [
            (trend.days || []).join("\u001f"),
            (trend.labels || []).join("\u001f"),
            (trend.cashIn || []).join("\u001f"),
            (trend.cashOut || []).join("\u001f"),
        ].join("\u001e");
    }

    formatMoney(value) {
        const amount = Number(value) || 0;
        const abs = Math.abs(amount).toLocaleString(undefined, {
            minimumFractionDigits: 0,
            maximumFractionDigits: 0,
        });
        return amount < 0 ? `Rs. -${abs}` : `Rs. ${abs}`;
    }

    formatCompactMoney(value) {
        const amount = Number(value) || 0;
        const abs = Math.abs(amount);
        const sign = amount < 0 ? "-" : "";
        const scaledLabel = (scaled, suffix) => {
            const rounded = scaled >= 10 ? Math.round(scaled) : Math.round(scaled * 10) / 10;
            return `${sign}${String(rounded).replace(/\.0$/, "")}${suffix}`;
        };
        if (abs >= 1000000) {
            return scaledLabel(abs / 1000000, "M");
        }
        if (abs >= 1000) {
            return scaledLabel(abs / 1000, "k");
        }
        return `${sign}${Math.round(abs)}`;
    }

    formatCompactRs(value) {
        const compact = this.formatCompactMoney(value);
        return compact.startsWith("-") ? `Rs. -${compact.slice(1)}` : `Rs. ${compact}`;
    }
    
    async fetchHqStats(options = {}) {
        this.state.isLoadingKpis = true;
        try {
            const stats = await this.orm.call(
                "res.company",
                "shahtaj_hq_portal_stats",
                [],
                { ops_date: this.state.opsDate || this.todayStr },
            );
            this.state.hqStats = Object.assign({}, this.state.hqStats, {
                distributor_active: 0,
                distributor_archived: 0,
                product_count: 0,
                ops_date: this.state.opsDate || this.todayStr,
                shops_total: 0,
                shops_by_distributor: [],
                orders_total: 0,
                orders_by_distributor: [],
                field_worker_count: 0,
                field_booker_count: 0,
                field_dm_count: 0,
            }, stats || {});
            if (stats?.ops_date && stats.ops_date !== this.state.opsDate) {
                this.state.opsDate = stats.ops_date;
            }
        } catch (error) {
            console.error("Failed to fetch HQ stats", error);
        } finally {
            this.state.isLoadingKpis = false;
        }
    }

    async fetchMasterKPIs(options = {}) {
        if (this.isManufacturer) {
            await this.fetchHqStats(options);
            return;
        }
        const force = Boolean(options && options.force);
        const token = ++this._kpiLoadToken;
        const opsDate = this.state.opsDate;
        const shopRegDate = this.state.shopRegDate;
        const cashRangeDays = this.state.cashRangeDays;
        this.state.isLoadingKpis = true;
        const key = ["overview", opsDate, shopRegDate, cashRangeDays].join("|");
        try {
            const next = await cachedRead(key, () => this.orm.call(
                "shahtaj.portal.read",
                "shahtaj_portal_overview",
                [opsDate, shopRegDate, cashRangeDays],
            ), { force });
            if (token !== this._kpiLoadToken) {
                return;
            }
            const payload = Object.assign({}, next);
            if (opsDate !== this.state.opsDate) {
                delete payload.todayCheckins;
                delete payload.dmShopVisits;
                delete payload.todayOrders;
                delete payload.todayDeliveries;
                delete payload.dmJobsToday;
                delete payload.todayInTransit;
                delete payload.todayDelivered;
            }
            if (shopRegDate !== this.state.shopRegDate) {
                delete payload.shopsRegisteredByOb;
            }
            if (cashRangeDays !== this.state.cashRangeDays) {
                delete payload.cashIn;
                delete payload.cashOut;
                delete payload.netCash;
                delete payload.stillOwed;
                delete payload.cashTrend;
            }
            Object.assign(this.state.kpis, payload);
        } catch (error) {
            console.error("Failed to fetch Master KPIs", error);
        } finally {
            if (token === this._kpiLoadToken) {
                this.state.isLoadingKpis = false;
            }
        }
    }

    async onOpsDateChange(ev) {
        const dateStr = ev.target.value;
        if (!dateStr || dateStr === this.state.opsDate) {
            return;
        }
        this.state.opsDate = dateStr;
        this.state.isLoadingOps = true;
        try {
            await this.fetchMasterKPIs();
        } finally {
            this.state.isLoadingOps = false;
        }
    }

    async onShopRegDateChange(ev) {
        const dateStr = ev.target.value;
        if (!dateStr || dateStr === this.state.shopRegDate) {
            return;
        }
        this.state.shopRegDate = dateStr;
        try {
            await this.fetchMasterKPIs();
        } catch (error) {
            console.error("Failed to fetch shop registration count", error);
        }
    }

    async setCashRangeDays(days) {
        if (this.state.cashRangeDays === days) {
            return;
        }
        this.state.cashRangeDays = days;
        this.state.isLoadingCash = true;
        try {
            await this.fetchMasterKPIs();
        } finally {
            this.state.isLoadingCash = false;
        }
    }

    async ensureChartJs() {
        if (window.Chart) {
            return window.Chart.default || window.Chart;
        }
        try {
            await loadBundle("web.chartjs_lib");
        } catch (_error) {
            await loadJS("/web/static/lib/Chart/Chart.js");
        }
        return window.Chart?.default || window.Chart;
    }

    destroyCashChart() {
        if (this._onCashChartResize) {
            window.removeEventListener("resize", this._onCashChartResize);
            this._onCashChartResize = null;
            this._cashChartResizeBound = false;
        }
        if (this.cashChart) {
            this.cashChart.destroy();
            this.cashChart = null;
        }
    }

    _cashTickLimit(width) {
        if (width < 280) {
            return 4;
        }
        if (width < 420) {
            return 6;
        }
        if (width < 640) {
            return 8;
        }
        return 10;
    }

    _syncCashChartTicks(chart) {
        const width = chart?.width || chart?.canvas?.clientWidth || 0;
        if (chart?.options?.scales?.x?.ticks) {
            chart.options.scales.x.ticks.maxTicksLimit = this._cashTickLimit(width);
        }
    }

    _bindCashChartResize() {
        if (this._cashChartResizeBound) {
            return;
        }
        this._onCashChartResize = () => {
            if (!this.cashChart) {
                return;
            }
            this._syncCashChartTicks(this.cashChart);
            this.cashChart.resize();
            this.cashChart.update("none");
        };
        window.addEventListener("resize", this._onCashChartResize);
        this._cashChartResizeBound = true;
    }

    _cashTrendDays(trend) {
        const days = (trend && trend.days) || [];
        if (days.length) {
            return days.slice();
        }
        return [];
    }

    openCashTrendDay(index) {
        const days = this._cashTrendDays(this.state.kpis.cashTrend);
        const day = days[index];
        if (!day) {
            this.openCash("all");
            return;
        }
        this.switchTab("financials", "cash", {
            filters: {
                cashDirection: "all",
                cashDateFrom: day,
                cashDateTo: day,
            },
        });
    }

    _applyCashTrend(chart, trend) {
        chart.data.labels = (trend.labels || []).slice();
        chart.data.datasets[0].data = (trend.cashIn || []).slice();
        chart.data.datasets[1].data = (trend.cashOut || []).slice();
        chart.$shahtajDays = this._cashTrendDays(trend);
        this._syncCashChartTicks(chart);
        chart.update();
    }

    async renderCashChart() {
        if (!this.canSeeCard("financials") || this.state.activeTab !== "overview" || this.state.isSwitchingTab) {
            this.destroyCashChart();
            return;
        }
        const canvas = this.cashChartRef.el;
        if (!canvas) {
            return;
        }
        const trend = this.state.kpis.cashTrend || { labels: [], days: [], cashIn: [], cashOut: [] };
        if (this.cashChart && this.cashChart.canvas === canvas) {
            this._cashChartToken += 1;
            this._applyCashTrend(this.cashChart, trend);
            return;
        }
        this._cashChartToken += 1;
        const token = this._cashChartToken;
        const ChartLib = await this.ensureChartJs();
        if (!ChartLib || token !== this._cashChartToken || this.cashChartRef.el !== canvas) {
            return;
        }
        this.destroyCashChart();
        const tickLimit = this._cashTickLimit(canvas.clientWidth || canvas.parentElement?.clientWidth || 0);
        this.cashChart = new ChartLib(canvas, {
            type: "line",
            data: {
                labels: trend.labels,
                datasets: [
                    {
                        label: "Cash in",
                        data: trend.cashIn,
                        borderColor: "#ca8a04",
                        backgroundColor: "rgba(202, 138, 4, 0.16)",
                        fill: true,
                        borderWidth: 2,
                        tension: 0.35,
                        pointRadius: 0,
                        pointHoverRadius: 4,
                        pointHitRadius: 12,
                        pointBackgroundColor: "#ca8a04",
                    },
                    {
                        label: "Cash out",
                        data: trend.cashOut,
                        borderColor: "#1d4ed8",
                        backgroundColor: "rgba(29, 78, 216, 0.14)",
                        fill: true,
                        borderWidth: 2,
                        tension: 0.35,
                        pointRadius: 0,
                        pointHoverRadius: 4,
                        pointHitRadius: 12,
                        pointBackgroundColor: "#1d4ed8",
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: { duration: 350 },
                interaction: { mode: "index", intersect: false },
                onHover: (event, elements) => {
                    const target = event?.native?.target;
                    if (target) {
                        target.style.cursor = elements.length ? "pointer" : "default";
                    }
                },
                onClick: (_event, elements) => {
                    const hit = elements && elements[0];
                    if (!hit) {
                        return;
                    }
                    this.openCashTrendDay(hit.index);
                },
                plugins: {
                    legend: {
                        labels: {
                            color: "#1e3a8a",
                            usePointStyle: true,
                            pointStyle: "circle",
                            boxWidth: 8,
                            boxHeight: 8,
                            font: { size: 11, weight: "600" },
                        },
                    },
                    tooltip: {
                        callbacks: {
                            title: (items) => {
                                const index = items[0]?.dataIndex;
                                const days = this.state.kpis.cashTrend?.days || [];
                                return days[index] || items[0]?.label || "";
                            },
                            label: (context) => `${context.dataset.label}: ${this.formatCompactRs(context.parsed.y)}`,
                        },
                    },
                },
                scales: {
                    x: {
                        ticks: {
                            color: "#1e40af",
                            maxRotation: 0,
                            autoSkip: true,
                            maxTicksLimit: tickLimit,
                        },
                        grid: { display: false },
                        border: { display: false },
                    },
                    y: {
                        beginAtZero: true,
                        ticks: {
                            color: "#1e40af",
                            maxTicksLimit: 5,
                            callback: (value) => this.formatCompactMoney(value),
                        },
                        grid: { color: "rgba(37, 99, 235, 0.14)" },
                        border: { display: false },
                    },
                },
            },
        });
        this.cashChart.$shahtajDays = this._cashTrendDays(trend);
        this._bindCashChartResize();
        this._syncCashChartTicks(this.cashChart);
    }
    get hasFinancialAccess() {
        return hasFinancialAccess();
    }

    get canMutate() {
        return canMutate();
    }

    get showPrices() {
        return showPrices();
    }

    get portalTitle() {
        return portalTitle();
    }

    get userName() {
        return user.name || session.name || "";
    }

    get companyName() {
        const companies = session.user_companies?.allowed_companies || {};
        const currentId = session.user_companies?.current_company;
        return companies[currentId]?.name || user.activeCompany?.name || "";
    }

    get userAvatarSrc() {
        return imageUrl("res.partner", user.partnerId, "avatar_128", {
            unique: user.writeDate,
        });
    }

    get isManufacturer() {
        return isManufacturerPortal();
    }

    canSee(tab, subTab = "", inner = "") {
        return canSee(tab, subTab, inner);
    }

    canSeeMenu(tab) {
        return canSee(tab);
    }

    canSeeCard(card) {
        return canSeeCard(card);
    }

    get currentYear() {
        return new Date().getFullYear();
    }

    _logoPreviewSrc(logoBase64) {
        if (!logoBase64) {
            return false;
        }
        if (String(logoBase64).startsWith("data:")) {
            return logoBase64;
        }
        return `data:image/png;base64,${logoBase64}`;
    }

    async loadPortalChrome() {
        try {
            const [profile, appInfo] = await Promise.all([
                this.orm.call("res.company", "shahtaj_get_company_profile", []),
                this.orm.call("res.company", "shahtaj_get_app_info", []),
            ]);
            this.state.companyLogoSrc = this._logoPreviewSrc(profile?.logo);
            this.state.appName = appInfo?.name || "Shahtaj Oil";
            this.state.appVersion = appInfo?.version || "";
        } catch (_error) {
            this.state.companyLogoSrc = false;
        }
    }

    get contentReady() {
        return this.state.renderedTab === this.state.activeTab
            && (this.state.renderedSubTab || "") === (this.state.activeSubTab || "");
    }

    get portalWaitCursor() {
        if (this.state.isSwitchingTab || this.state.isSidebarLocked) {
            return true;
        }
        if (!this.contentReady || this.state.renderedTab !== "overview") {
            return false;
        }
        return this.state.isLoadingKpis
            || this.state.isLoadingOps
            || this.state.isLoadingCash;
    }

    _applyPortalCursor(wait) {
        let style = document.getElementById("so-portal-cursor");
        if (!style) {
            style = document.createElement("style");
            style.id = "so-portal-cursor";
            document.head.appendChild(style);
        }
        this._cursorReleaseArmed = false;
        if (this._cursorHold) {
            this._cursorHold.style.removeProperty("cursor");
            this._cursorHold = null;
        }
        if (wait) {
            style.textContent = "html, html * { cursor: wait !important; }";
            return;
        }
        style.textContent = "html, html * { cursor: default !important; }";
        if (this._cursorX == null) {
            return;
        }
        const hit = document.elementFromPoint(this._cursorX, this._cursorY);
        if (!hit) {
            return;
        }
        hit.style.setProperty("cursor", "default", "important");
        this._cursorHold = hit;
    }

    get showFieldCard() {
        return this.canSeeCard("checkins")
            || this.canSeeCard("orders")
            || this.canSeeCard("dispatch")
            || this.canSeeCard("deliveryJobs");
    }

    get showObOps() {
        return this.canSeeCard("checkins") || this.canSeeCard("orders");
    }

    get showDmOps() {
        return this.canSeeCard("checkins")
            || this.canSeeCard("dispatch")
            || this.canSeeCard("deliveryJobs");
    }

    get showDmVisits() {
        return this.canSeeCard("checkins") || this.canSeeCard("deliveryJobs");
    }

    get showStaffCard() {
        return this.canSeeCard("staffBookers") || this.canSeeCard("deliveryMen");
    }

    get showMidRow() {
        return this.showStaffCard || this.canSeeCard("warehouse") || this.canSeeCard("schedules");
    }

    get showFinanceRow() {
        return this.canSeeCard("financials") || this.canSeeCard("invoices");
    }

    get overviewSpans() {
        const has = (card) => this.canSeeCard(card);
        const spans = {};
        if (has("territory") && this.showFieldCard) {
            spans.territory = 7;
            spans.field = 5;
        } else if (has("territory")) {
            spans.territory = 12;
        }

        const mid = ["staff", "warehouse", "schedules"].filter((card) => {
            if (card === "staff") return this.showStaffCard;
            return has(card);
        });
        if (mid.length === 3) {
            mid.forEach((card) => { spans[card] = 4; });
        } else if (mid.length === 2) {
            mid.forEach((card) => { spans[card] = 6; });
        } else if (mid.length === 1) {
            spans[mid[0]] = 12;
        }

        if (has("financials") && has("invoices")) {
            spans.financials = 8;
            spans.invoices = 4;
        } else if (has("financials")) {
            spans.financials = 12;
        } else if (has("invoices")) {
            spans.invoices = 12;
        }

        if (this.showFieldCard && !spans.field) {
            const row = ["field"];
            if (mid.length && mid.length < 3) {
                row.push(...mid);
            } else if (!mid.length && has("invoices") && !has("financials")) {
                row.push("invoices");
            }
            const span = Math.floor(12 / row.length);
            const remainder = 12 - span * row.length;
            row.forEach((card, index) => {
                spans[card] = span + (index === row.length - 1 ? remainder : 0);
            });
        }
        return spans;
    }

    overviewSpanClass(card) {
        return `so-ov-span-${this.overviewSpans[card] || 12}`;
    }

    get obMetricColClass() {
        const count = (this.canSeeCard("checkins") ? 1 : 0) + (this.canSeeCard("orders") ? 1 : 0);
        return count <= 1 ? "col-12" : "col-6";
    }

    get dmMetricColClass() {
        const count = (this.showDmVisits ? 1 : 0)
            + (this.canSeeCard("dispatch") ? 1 : 0)
            + (this.canSeeCard("deliveryJobs") ? 3 : 0);
        if (count <= 1) return "col-12";
        if (count === 2) return "col-6";
        return "col-6 col-sm-4";
    }

    get invoiceMetricColClass() {
        return (this.overviewSpans.invoices || 12) >= 12 ? "col-6 col-xl-3" : "col-6";
    }

    get overviewDateLabel() {
        return new Date().toLocaleDateString("en-GB", {
            weekday: "long",
            day: "numeric",
            month: "long",
            year: "numeric",
        });
    }

    get isOpsDateToday() {
        return (this.state.opsDate || this.todayStr) === this.todayStr;
    }

    get opsDateLabel() {
        if (this.isOpsDateToday) {
            return "today";
        }
        const date = new Date(`${this.state.opsDate}T00:00:00`);
        return date.toLocaleDateString("en-GB", {
            day: "numeric",
            month: "short",
            year: "numeric",
        });
    }

    get onlineBookerPct() {
        const total = this.state.kpis.totalBookers;
        if (!total) {
            return 0;
        }
        return Math.round((this.state.kpis.onlineBookers / total) * 100);
    }

    get onlineFieldPct() {
        const total = this.state.kpis.totalBookers + this.state.kpis.totalDeliveryMen;
        if (!total) {
            return 0;
        }
        return Math.round(((this.state.kpis.onlineBookers + this.state.kpis.onlineDeliveryMen) / total) * 100);
    }

    get inStockProducts() {
        return Math.max(0, this.state.kpis.totalProducts - this.state.kpis.outOfStockProducts);
    }

    get hasAttentionItems() {
        if (this.state.isLoadingKpis) {
            return false;
        }
        const kpis = this.state.kpis;
        return (this.canSeeCard("territory") && kpis.pendingShops > 0)
            || (this.canSeeCard("deliveryJobs") && kpis.pendingDeliveries > 0)
            || (this.canSeeCard("dispatch") && kpis.ordersToDispatch > 0)
            || (this.canSeeCard("deliveryJobs") && kpis.dmInTransit > 0)
            || (this.canSeeCard("warehouse") && kpis.outOfStockProducts > 0)
            || (this.canSeeCard("invoices") && kpis.toInvoice > 0);
    }

    _applyNavFilters(filters = {}) {
        const next = filters || {};
        this.state.shopStatus = next.shopStatus || 'all';
        this.state.shopRegisteredOn = next.shopRegisteredOn || '';
        this.state.shopRegistrar = next.shopRegistrar || 'all';
        this.state.staffStatus = next.staffStatus || 'all';
        this.state.stockStatus = next.stockStatus || 'all';
        this.state.orderDate = next.orderDate || '';
        this.state.dispatchDate = next.dispatchDate || '';
        this.state.dmDate = next.dmDate || '';
        this.state.dmFieldState = next.dmFieldState || 'all';
        this.state.dmState = next.dmState || 'all';
        this.state.invoiceStatus = next.invoiceStatus || 'all';
        this.state.cashDirection = next.cashDirection || 'all';
        this.state.cashDateFrom = next.cashDateFrom || '';
        this.state.cashDateTo = next.cashDateTo || '';
        this.state.checkinPurpose = next.checkinPurpose || 'all';
        this.state.checkinRole = next.checkinRole || 'all';
        this.state.checkinDate = next.checkinDate || '';
    }

    _opsDay() {
        return this.state.opsDate || this.todayStr;
    }

    _pktDateToUtcBounds(dateStr) {
        const start = new Date(`${dateStr}T00:00:00+05:00`);
        const end = new Date(`${dateStr}T23:59:59+05:00`);
        const toOdooUtc = (d) => d.toISOString().slice(0, 19).replace("T", " ");
        return { start: toOdooUtc(start), end: toOdooUtc(end) };
    }

    openStaff(role = 'order_booker', status = 'all') {
        this.state.staffRole = role;
        this.switchTab('staff', '', { filters: { staffStatus: status } });
    }

    openShops(filters = {}) {
        this.switchTab('territory', 'shops', { filters });
    }

    openRegisteredShops() {
        this.openShops({
            shopRegisteredOn: this.state.shopRegDate || this.todayStr,
            shopRegistrar: 'order_booker',
        });
    }

    openStock(status = 'all') {
        this.switchTab('warehouse', 'management', { filters: { stockStatus: status } });
    }

    openLiveOrders() {
        this.switchTab('operations', 'orders', { filters: { orderDate: this._opsDay() } });
    }

    openDeliveries(subTab = 'dispatch', filters = {}) {
        const forceBusy = this.state.activeTab === 'operations'
            && this.state.activeSubTab === 'deliveries'
            && this.state.deliveriesSubTab !== subTab;
        this.state.deliveriesSubTab = subTab;
        this.switchTab('operations', 'deliveries', { forceBusy, filters });
    }

    openDmOperations() {
        const inner = canSee("operations", "deliveries", "dispatch")
            ? "dispatch"
            : defaultDeliveriesSub();
        this.openDeliveries(inner);
    }

    openToDispatch() {
        this.openDeliveries('dispatch', { dispatchDate: this._opsDay() });
    }

    openDmJobs(extra = {}) {
        this.openDeliveries('jobs', { dmDate: this._opsDay(), ...extra });
    }

    openCheckins() {
        this.switchTab('operations', 'checkins');
    }

    openTodayCheckins() {
        this.openObCheckins();
    }

    openObCheckins() {
        if (!canSee('operations', 'checkins')) {
            return;
        }
        this.switchTab('operations', 'checkins', {
            filters: {
                checkinPurpose: 'check_in',
                checkinRole: 'order_booker',
                checkinDate: this._opsDay(),
            },
        });
    }

    openDmCheckins() {
        if (!canSee('operations', 'checkins')) {
            return;
        }
        this.switchTab('operations', 'checkins', {
            filters: {
                checkinPurpose: 'all',
                checkinRole: 'delivery_man',
                checkinDate: this._opsDay(),
            },
        });
    }

    openCash(direction) {
        const { from, to } = this._getCashDateRange();
        this.switchTab('financials', 'cash', {
            filters: {
                cashDirection: direction,
                cashDateFrom: from,
                cashDateTo: to,
            },
        });
    }

    openCustomerInvoices(status = 'all') {
        this.switchTab('financials', 'customer_invoices', { filters: { invoiceStatus: status } });
    }

    toggleMenu(menuName, defaultSubTab = '') {
        const isCurrentlyOpen = this.state.expandedMenus[menuName];
        for (let key in this.state.expandedMenus) {
            this.state.expandedMenus[key] = false;
        }
        this.state.expandedMenus[menuName] = !isCurrentlyOpen;
        if (!this.state.expandedMenus[menuName]) {
            return;
        }
        const sub = (defaultSubTab && canSee(menuName, defaultSubTab))
            ? defaultSubTab
            : firstAllowedSub(menuName);
        this.switchTab(menuName, sub);
    }

    _selectMenu(tabName) {
        for (let key in this.state.expandedMenus) {
            this.state.expandedMenus[key] = false;
        }
        if (this.state.expandedMenus[tabName] !== undefined) {
            this.state.expandedMenus[tabName] = true;
        }
        this.state.isSidebarOpen = false;
    }
    _guardNavigation(tabName, subTabName) {
        if (tabName === 'staff') {
            const role = canSee('staff', this.state.staffRole) ? this.state.staffRole : defaultStaffRole();
            this.state.staffRole = role || defaultStaffRole();
        }
        if (tabName === 'field_network' && (!subTabName || subTabName === 'archived')) {
            subTabName = 'staff';
        }
        if (tabName === 'operations' && subTabName === 'all_deliveries') {
            subTabName = 'deliveries';
            this.state.deliveriesSubTab = 'jobs';
        }
        if (tabName === 'operations' && subTabName === 'deliveries') {
            const inner = this.state.deliveriesSubTab || defaultDeliveriesSub();
            this.state.deliveriesSubTab = canSee('operations', 'deliveries', inner)
                ? inner
                : defaultDeliveriesSub();
        }
        const inner = tabName === 'operations' && subTabName === 'deliveries'
            ? this.state.deliveriesSubTab
            : '';
        if (!canSee(tabName, subTabName, inner)) {
            const home = defaultHome();
            return { tabName: home.tab, subTabName: home.sub || '' };
        }
        return { tabName, subTabName };
    }
    _paintSidebarNav(tabName, subTabName = "") {
        const root = this.el;
        if (!root) {
            return;
        }
        const menuStyleActive = "background-color: #0f172a; color: #ffffff;";
        const menuStyleIdle = "color: #4b5563; background-color: transparent;";
        const subStyleActive = "color: #0f172a; background-color: #e2e8f0; font-weight: 700;";
        const subStyleIdle = "color: #6b7280; background-color: transparent;";
        root.querySelectorAll("[data-shahtaj-nav]").forEach((el) => {
            const nav = el.getAttribute("data-shahtaj-nav") || "";
            const isMenu = el.hasAttribute("data-shahtaj-menu");
            const sub = el.getAttribute("data-shahtaj-sub") || "";
            const group = (el.getAttribute("data-shahtaj-sub-group") || "")
                .split(",")
                .map((part) => part.trim())
                .filter(Boolean);
            let active = false;
            if (isMenu) {
                active = nav === tabName;
                el.style.cssText = active ? menuStyleActive : menuStyleIdle;
            } else if (group.length) {
                active = nav === tabName && group.includes(subTabName || "");
                el.style.cssText = active ? subStyleActive : subStyleIdle;
            } else {
                active = nav === tabName && sub === (subTabName || "");
                el.style.cssText = active ? subStyleActive : subStyleIdle;
            }
        });
        // Expand the active menu accordion immediately (before Owl flush).
        root.querySelectorAll(".smooth-accordion").forEach((acc) => {
            const menuBtn = acc.previousElementSibling;
            const nav = menuBtn && menuBtn.getAttribute("data-shahtaj-nav");
            if (nav && nav === tabName) {
                acc.classList.add("open");
            } else if (menuBtn && menuBtn.hasAttribute("data-shahtaj-menu")) {
                acc.classList.remove("open");
            }
        });
    }

    async switchTab(tabName, subTabName = '', options = {}) {
        if (tabName === 'staff' && !this.state.staffRole) {
            this.state.staffRole = defaultStaffRole();
        }
        const guarded = this._guardNavigation(tabName, subTabName);
        tabName = guarded.tabName;
        subTabName = guarded.subTabName || '';

        this._applyNavFilters(options.filters);

        const sameTab = this.state.activeTab === tabName;
        const sameSub = sameTab && (this.state.activeSubTab || '') === subTabName;
        this._selectMenu(tabName);
        if (sameSub && !options.forceBusy) {
            this._paintSidebarNav(tabName, subTabName);
            return;
        }

        this.state.activeTab = tabName;
        this.state.activeSubTab = subTabName;
        this.state.isSwitchingTab = this.state.renderedTab !== tabName
            || (this.state.renderedSubTab || '') !== subTabName;

        // Paint sidebar synchronously before any await / content mount / RPC.
        this._paintSidebarNav(tabName, subTabName);

        const token = ++this._navToken;
        try {
            // Double rAF: first schedules paint, second runs after the browser has painted.
            await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
            if (token !== this._navToken) {
                return;
            }
            this.state.renderedTab = tabName;
            this.state.renderedSubTab = subTabName;
            if (tabName === 'overview') {
                if (this.isManufacturer) {
                    this.fetchHqStats();
                } else {
                    this.fetchMasterKPIs();
                }
            }
        } finally {
            if (token === this._navToken) {
                this.state.isSwitchingTab = false;
            }
        }
    }
    toggleSidebar() {
        this.state.isSidebarOpen = !this.state.isSidebarOpen;
    }
}

ShahtajDashboard.template = "shahtaj_oil.DashboardViewTemplate";
registry.category("actions").add("shahtaj_dashboard_tag", ShahtajDashboard);
