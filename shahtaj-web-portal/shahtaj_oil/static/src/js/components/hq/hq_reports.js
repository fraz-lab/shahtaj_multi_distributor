/** @odoo-module **/

import {
    Component,
    useState,
    useRef,
    onWillStart,
    onMounted,
    onWillUnmount,
    onWillDestroy,
    useEffect,
} from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { loadBundle, loadJS } from "@web/core/assets";
import { openPortalBusy, releaseOwnerPortalBusy } from "../../shahtaj_access";

const REPORT_TABS = [
    { id: "orders", label: "Orders" },
    { id: "shops", label: "Shops" },
    { id: "deliveries", label: "Deliveries" },
    { id: "visits", label: "Visits" },
    { id: "products", label: "Products" },
];

const CHART_PALETTE = [
    { stroke: "#0f766e", fill: "rgba(15, 118, 110, 0.22)" },
    { stroke: "#1d4ed8", fill: "rgba(29, 78, 216, 0.18)" },
    { stroke: "#b45309", fill: "rgba(180, 83, 9, 0.18)" },
    { stroke: "#7c3aed", fill: "rgba(124, 58, 237, 0.16)" },
    { stroke: "#be123c", fill: "rgba(190, 18, 60, 0.16)" },
    { stroke: "#0e7490", fill: "rgba(14, 116, 144, 0.18)" },
    { stroke: "#4d7c0f", fill: "rgba(77, 124, 15, 0.18)" },
    { stroke: "#9333ea", fill: "rgba(147, 51, 234, 0.16)" },
];

export class HqReports extends Component {
    static template = "shahtaj_oil.HqReports";
    static props = {
        requestedSubTab: { type: String, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.chartRef = useRef("hqReportChart");
        this.chart = null;
        this._chartToken = 0;
        this._loadToken = 0;

        const today = this._todayStr();
        this.state = useState({
            reportType: this._normalizeSub(this.props.requestedSubTab),
            dateFrom: "",
            dateTo: today,
            companyId: "all",
            productId: "all",
            shopMode: "registered",
            distributors: [],
            products: [],
            isLoadingMeta: true,
            isLoadingSeries: false,
            chartReady: false,
            fadeIn: true,
            series: {
                labels: [],
                datasets: [],
                total: 0,
                unit: "count",
                bucket: "month",
                date_from: "",
                date_to: "",
            },
        });

        onWillStart(async () => {
            await this.loadMeta();
            await this.loadSeries();
        });
        onMounted(() => {
            this.renderChart();
        });
        useEffect(
            () => {
                const next = this._normalizeSub(this.props.requestedSubTab);
                if (next !== this.state.reportType) {
                    this.state.reportType = next;
                    this.loadSeries();
                }
            },
            () => [this.props.requestedSubTab]
        );
        useEffect(
            () => {
                this.renderChart();
            },
            () => [
                this.state.series.labels,
                this.state.series.datasets,
                this.state.isLoadingSeries,
                this.state.reportType,
            ]
        );
        onWillUnmount(() => this.destroyChart());
        onWillDestroy(() => releaseOwnerPortalBusy(this));
    }

    get reportTabs() {
        return REPORT_TABS;
    }

    get reportTitle() {
        const tab = REPORT_TABS.find((t) => t.id === this.state.reportType);
        return tab ? tab.label : "Reports";
    }

    get totalLabel() {
        const unit = this.state.series.unit || "count";
        if (unit === "qty") {
            return "Total qty";
        }
        if (unit === "orders") {
            return "Total orders";
        }
        if (unit === "shops") {
            return "Shops";
        }
        if (unit === "jobs") {
            return "Delivery jobs";
        }
        if (unit === "visits") {
            return "Visits";
        }
        return "Total";
    }

    get bucketLabel() {
        return this.state.series.bucket === "day" ? "Daily" : "Monthly";
    }

    get showShopMode() {
        return this.state.reportType === "shops";
    }

    get showProductFilter() {
        return this.state.reportType === "products";
    }

    get showDistFilter() {
        return true;
    }

    _todayStr() {
        const d = new Date();
        const y = d.getFullYear();
        const m = String(d.getMonth() + 1).padStart(2, "0");
        const day = String(d.getDate()).padStart(2, "0");
        return `${y}-${m}-${day}`;
    }

    _normalizeSub(sub) {
        const allowed = new Set(REPORT_TABS.map((t) => t.id));
        if (sub && allowed.has(sub)) {
            return sub;
        }
        return "orders";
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

    destroyChart() {
        if (this.chart) {
            this.chart.destroy();
            this.chart = null;
        }
    }

    async loadMeta() {
        this.state.isLoadingMeta = true;
        try {
            const meta = await this.orm.call("res.company", "shahtaj_hq_report_meta", []);
            this.state.distributors = meta.distributors || [];
            this.state.products = meta.products || [];
            this.state.dateFrom = meta.default_date_from || this.state.dateFrom;
            this.state.dateTo = meta.default_date_to || this.state.dateTo;
        } catch (error) {
            this.notification.add(
                error.data?.message || error.message || "Failed to load report filters",
                { type: "danger" }
            );
        } finally {
            this.state.isLoadingMeta = false;
        }
    }

    async loadSeries() {
        const token = ++this._loadToken;
        this.state.isLoadingSeries = true;
        this.state.fadeIn = false;
        const endBusy = openPortalBusy(this);
        try {
            const companyId =
                this.state.companyId && this.state.companyId !== "all"
                    ? parseInt(this.state.companyId, 10)
                    : false;
            const productId =
                this.state.productId && this.state.productId !== "all"
                    ? parseInt(this.state.productId, 10)
                    : false;
            const series = await this.orm.call(
                "res.company",
                "shahtaj_hq_report_series",
                [],
                {
                    report_type: this.state.reportType,
                    date_from: this.state.dateFrom || false,
                    date_to: this.state.dateTo || false,
                    company_id: companyId || false,
                    product_id: productId || false,
                    shop_mode: this.state.shopMode || "registered",
                }
            );
            if (token !== this._loadToken) {
                return;
            }
            this.state.series = {
                labels: series.labels || [],
                datasets: series.datasets || [],
                total: series.total || 0,
                unit: series.unit || "count",
                bucket: series.bucket || "month",
                date_from: series.date_from || "",
                date_to: series.date_to || "",
            };
            requestAnimationFrame(() => {
                this.state.fadeIn = true;
            });
        } catch (error) {
            if (token !== this._loadToken) {
                return;
            }
            this.notification.add(
                error.data?.message || error.message || "Failed to load report data",
                { type: "danger" }
            );
        } finally {
            endBusy();
            if (token === this._loadToken) {
                this.state.isLoadingSeries = false;
            }
        }
    }

    onReportTab(tabId) {
        if (tabId === this.state.reportType) {
            return;
        }
        this.state.reportType = tabId;
        window.dispatchEvent(
            new CustomEvent("shahtaj-dashboard-switch", {
                detail: { tab: "reports", subTab: tabId },
            })
        );
        this.loadSeries();
    }

    onFilterChange() {
        this.loadSeries();
    }

    onRefresh() {
        this.loadSeries();
    }

    _gradientFor(ctx, color) {
        const chartArea = ctx.chart.chartArea;
        if (!chartArea) {
            return color.fill;
        }
        const gradient = ctx.chart.ctx.createLinearGradient(0, chartArea.top, 0, chartArea.bottom);
        gradient.addColorStop(0, color.fill);
        gradient.addColorStop(1, "rgba(255, 255, 255, 0)");
        return gradient;
    }

    _buildDatasets(ChartLib, canvas) {
        const series = this.state.series.datasets || [];
        return series.map((ds, index) => {
            const palette = CHART_PALETTE[index % CHART_PALETTE.length];
            return {
                label: ds.label || `Series ${index + 1}`,
                data: (ds.data || []).slice(),
                borderColor: palette.stroke,
                backgroundColor: (ctx) => this._gradientFor(ctx, palette),
                borderWidth: 2.5,
                pointRadius: 3,
                pointHoverRadius: 5,
                pointBackgroundColor: "#ffffff",
                pointBorderColor: palette.stroke,
                pointBorderWidth: 2,
                fill: true,
                tension: 0.35,
            };
        });
    }

    async renderChart() {
        const canvas = this.chartRef.el;
        if (!canvas || this.state.isLoadingSeries) {
            return;
        }
        this._chartToken += 1;
        const token = this._chartToken;
        const ChartLib = await this.ensureChartJs();
        if (!ChartLib || token !== this._chartToken || this.chartRef.el !== canvas) {
            return;
        }
        const labels = (this.state.series.labels || []).slice();
        const datasets = this._buildDatasets(ChartLib, canvas);
        if (this.chart && this.chart.canvas === canvas) {
            this.chart.data.labels = labels;
            this.chart.data.datasets = datasets;
            this.chart.update("active");
            this.state.chartReady = true;
            return;
        }
        this.destroyChart();
        this.chart = new ChartLib(canvas, {
            type: "line",
            data: { labels, datasets },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: {
                    duration: 450,
                    easing: "easeOutQuart",
                },
                interaction: { mode: "index", intersect: false },
                plugins: {
                    legend: {
                        display: datasets.length > 1,
                        position: "bottom",
                        labels: {
                            boxWidth: 12,
                            usePointStyle: true,
                            color: "#334155",
                            font: { weight: "600", size: 11 },
                        },
                    },
                    tooltip: {
                        backgroundColor: "rgba(15, 23, 42, 0.92)",
                        titleFont: { weight: "700" },
                        padding: 10,
                        callbacks: {
                            label: (context) => {
                                const value = context.parsed.y;
                                const unit = this.state.series.unit || "";
                                return ` ${context.dataset.label}: ${value}${unit === "qty" ? " qty" : ""}`;
                            },
                        },
                    },
                },
                scales: {
                    x: {
                        grid: { display: false },
                        ticks: {
                            color: "#64748b",
                            maxRotation: 0,
                            autoSkip: true,
                            maxTicksLimit: 10,
                            font: { size: 11, weight: "600" },
                        },
                    },
                    y: {
                        beginAtZero: true,
                        grace: "8%",
                        grid: { color: "rgba(148, 163, 184, 0.25)" },
                        ticks: {
                            color: "#64748b",
                            precision: 0,
                            font: { size: 11, weight: "600" },
                        },
                    },
                },
            },
        });
        this.state.chartReady = true;
    }
}
