/** @odoo-module **/

import { OperationsBase } from "./operations_base";

const VISIT_STATE_LABELS = {
    completed: "Completed",
    in_progress: "In Progress",
    pending: "Pending",
    skipped: "Skipped",
    cancelled: "Cancelled",
};

const COMPLETION_FILTERS = [
    { key: "all", label: "All" },
    { key: "complete", label: "Complete" },
    { key: "incomplete", label: "Incomplete" },
];

const OUTCOME_FILTERS = [
    { key: "all", label: "All" },
    { key: "order", label: "Order" },
    { key: "no_order", label: "No Order" },
    { key: "shop_closed", label: "Shop Closed" },
    { key: "incomplete", label: "Incomplete" },
    { key: "not_visited", label: "Not Visited" },
    { key: "in_progress", label: "In Progress" },
    { key: "undone", label: "Undone" },
];

export class BookersPerformance extends OperationsBase {
    setup() {
        super.setup();
        this.state.scheduleVisits = [];
        this.state.scheduleVisitsLoading = false;
        this.state.scheduleVisitFilters = { completion: "all", outcome: "all" };
        this.state.bookerDayOrders = [];
        this.state.bookerDayOrdersLoading = false;
        this.state.bookerDayTotalValue = 0;
        this.state.bookerDayTotalWeightKg = 0;
        this.state.bookerDayParties = [];
        this.state.bookerDayProducts = [];
        this.state.bookerDayPartyCount = 0;
        this.state.bookerDayProductCount = 0;
        this.state.bookerDayProductsOpen = false;
        this.state.bookerDayProductView = "party";
        this.state.bookerDayExpandedParties = {};
        this.state.bookerDayExpandedProducts = {};
        this._scheduleVisitLoad = 0;
        this._bookerDayOrderLoad = 0;
    }

    scheduleVisitCompletionFilters() {
        return COMPLETION_FILTERS;
    }

    scheduleVisitOutcomeFilters() {
        return OUTCOME_FILTERS;
    }

    viewSchedule(sched) {
        const visitDate = this._resolveScheduleVisitDate(sched);
        this.state.scheduleVisitFilters = { completion: "all", outcome: "all" };
        this.state.scheduleVisits = [];
        this._resetBookerDayOrders();
        this.state.selectedSchedule = {
            ...sched,
            visitDate,
            visitDateIsInferred: !sched.occurrenceDate,
        };
        this.loadScheduleVisits(this.state.selectedSchedule);
        this.loadBookerDayOrders(this.state.selectedSchedule);
    }

    closeSchedule() {
        this._scheduleVisitLoad += 1;
        this._bookerDayOrderLoad += 1;
        this.state.selectedSchedule = null;
        this.state.scheduleVisits = [];
        this.state.scheduleVisitsLoading = false;
        this._resetBookerDayOrders();
    }

    _resetBookerDayOrders() {
        this.state.bookerDayOrders = [];
        this.state.bookerDayOrdersLoading = false;
        this.state.bookerDayTotalValue = 0;
        this.state.bookerDayTotalWeightKg = 0;
        this.state.bookerDayParties = [];
        this.state.bookerDayProducts = [];
        this.state.bookerDayPartyCount = 0;
        this.state.bookerDayProductCount = 0;
        this.state.bookerDayProductsOpen = false;
        this.state.bookerDayProductView = "party";
        this.state.bookerDayExpandedParties = {};
        this.state.bookerDayExpandedProducts = {};
    }

    formatBookerDayWeight(kg) {
        const value = Number(kg) || 0;
        return `${value.toLocaleString(undefined, {
            minimumFractionDigits: 0,
            maximumFractionDigits: 2,
        })} kg`;
    }

    formatBookerDayDate(value) {
        const date = this._parseOdooUtc(value);
        if (!date) return value ? String(value) : "—";
        const day = date.toLocaleDateString("en-GB", {
            timeZone: "Asia/Karachi",
            day: "numeric",
            month: "short",
            year: "numeric",
        });
        const time = date.toLocaleTimeString("en-GB", {
            timeZone: "Asia/Karachi",
            hour: "numeric",
            minute: "2-digit",
            hour12: true,
        });
        return `${day} · ${time} PKT`;
    }

    formatBookerDayQty(qty, uom) {
        const qtyLabel = this._formatQty(qty);
        return uom ? `${qtyLabel} ${uom}` : qtyLabel;
    }

    bookerDayOrderStateLabel(state) {
        return ({
            draft: "Draft",
            sent: "Quotation",
            sale: "Confirmed",
            done: "Done",
        })[state] || state || "—";
    }

    bookerDayOrderStateClass(state) {
        if (state === "sale" || state === "done") return "bg-success text-white";
        if (state === "draft" || state === "sent") return "bg-secondary text-dark";
        return "bg-light text-dark border";
    }

    toggleBookerDayProducts() {
        this.state.bookerDayProductsOpen = !this.state.bookerDayProductsOpen;
    }

    setBookerDayProductView(view) {
        this.state.bookerDayProductView = view === "product" ? "product" : "party";
    }

    toggleBookerDayParty(shopId) {
        const key = String(shopId || "none");
        this.state.bookerDayExpandedParties = {
            ...this.state.bookerDayExpandedParties,
            [key]: !this.state.bookerDayExpandedParties[key],
        };
    }

    isBookerDayPartyOpen(shopId) {
        return !!this.state.bookerDayExpandedParties[String(shopId || "none")];
    }

    toggleBookerDayProduct(productId) {
        const key = String(productId || "none");
        this.state.bookerDayExpandedProducts = {
            ...this.state.bookerDayExpandedProducts,
            [key]: !this.state.bookerDayExpandedProducts[key],
        };
    }

    isBookerDayProductOpen(productId) {
        return !!this.state.bookerDayExpandedProducts[String(productId || "none")];
    }

    async printScheduleVisits() {
        if (this.state.isPrintingList || this.state.scheduleVisitsLoading || this.state.bookerDayOrdersLoading) return;
        const sched = this.state.selectedSchedule;
        if (!sched) return;
        this.state.isPrintingList = true;
        try {
            const filters = this.state.scheduleVisitFilters;
            const completion = COMPLETION_FILTERS.find((f) => f.key === filters.completion);
            const outcome = OUTCOME_FILTERS.find((f) => f.key === filters.outcome);
            const rows = this.scheduleVisitRows();
            await this._openListPrint(
                "Booker Performance — Shop Visits",
                [
                    this._printFilter("Booker", sched.bookerName),
                    this._printFilter("Route", sched.route),
                    this._printFilter("Zone", sched.zone),
                    this._printFilter("Day", sched.day),
                    this._printFilter("Date", this.formatScheduleVisitDate(sched.visitDate)),
                    this._printFilter("Completion", completion && completion.key !== "all" ? completion.label : ""),
                    this._printFilter("Outcome", outcome && outcome.key !== "all" ? outcome.label : ""),
                ],
                ["Shop", "Order", "Check-in", "Status", "Outcome", "Duration", "Order Total", "Notes"],
                rows.map((row) => [
                    row.shop || "",
                    row.orderName || "",
                    row.checkIn || "",
                    row.statusLabel || "",
                    row.outcomeLabel || "",
                    row.durationLabel || "",
                    row.orderLabel || "",
                    row.notes || "",
                ]),
            );
            const dayOrders = this.state.bookerDayOrders || [];
            if (dayOrders.length) {
                await this._openListPrint(
                    "Booker Performance — Daily Orders",
                    [
                        this._printFilter("Booker", sched.bookerName),
                        this._printFilter("Date", this.formatScheduleVisitDate(sched.visitDate)),
                        this._printFilter("Total Order Value (Rs.)", this._formatRs(this.state.bookerDayTotalValue)),
                        this._printFilter("Total Order Weight (KG)", this.formatBookerDayWeight(this.state.bookerDayTotalWeightKg)),
                    ],
                    ["Order", "Shop", "Source", "Status", "Order Value", "Weight", "Entered by"],
                    dayOrders.map((row) => [
                        row.name || "",
                        row.shop || "",
                        row.sourceLabel || "",
                        row.stateLabel || "",
                        row.amountLabel || "",
                        row.weightLabel || "",
                        row.enteredBy || "",
                    ]),
                );
            }
            const parties = this.state.bookerDayParties || [];
            if (parties.length) {
                const productRows = [];
                parties.forEach((party) => {
                    (party.products || []).forEach((product) => {
                        productRows.push([
                            party.shop || "",
                            product.product || "",
                            product.qtyLabel || "",
                            product.weightLabel || "",
                        ]);
                    });
                });
                await this._openListPrint(
                    "Booker Performance — Products by Party",
                    [
                        this._printFilter("Booker", sched.bookerName),
                        this._printFilter("Date", this.formatScheduleVisitDate(sched.visitDate)),
                    ],
                    ["Party", "Product", "Qty", "Weight"],
                    productRows,
                );
            }
        } catch (error) {
            this.notification.add(error?.data?.message || error?.message || "Print failed.", { type: "danger" });
        } finally {
            this.state.isPrintingList = false;
        }
    }

    setScheduleVisitFilter(group, value) {
        this.state.scheduleVisitFilters[group] = value;
    }

    scheduleVisitFilterClass(group, key) {
        const active = this.state.scheduleVisitFilters[group] === key;
        return active ? "btn btn-sm btn-dark fw-bold" : "btn btn-sm btn-light border fw-bold text-dark";
    }

    scheduleVisitCount(group, key) {
        const filters = this.state.scheduleVisitFilters;
        return this.state.scheduleVisits.filter((row) => {
            if (group === "completion") {
                if (filters.outcome !== "all" && row.outcomeKey !== filters.outcome) return false;
                return key === "all" || row.completion === key;
            }
            if (filters.completion !== "all" && row.completion !== filters.completion) return false;
            return key === "all" || row.outcomeKey === key;
        }).length;
    }

    scheduleVisitRows() {
        const filters = this.state.scheduleVisitFilters;
        return this.state.scheduleVisits.filter((row) => {
            if (filters.completion !== "all" && row.completion !== filters.completion) return false;
            if (filters.outcome !== "all" && row.outcomeKey !== filters.outcome) return false;
            return true;
        });
    }

    scheduleVisitOutcomeClass(key) {
        return ({
            order: "so-badge-order",
            no_order: "so-badge-no-order",
            shop_closed: "so-badge-closed",
            incomplete: "so-badge-incomplete",
            undone: "so-badge-undone",
            in_progress: "so-badge-progress",
            not_visited: "so-badge-pending",
        })[key] || "so-badge-pending";
    }

    scheduleVisitStatusClass(row) {
        if (row.outcomeKey === "in_progress" || row.statusState === "in_progress") {
            return "so-badge-progress";
        }
        if (row.completion === "complete") return "so-badge-complete";
        return "so-badge-incomplete";
    }

    formatScheduleVisitDate(dateStr) {
        if (!dateStr) return "";
        const date = new Date(`${dateStr}T12:00:00+05:00`);
        if (Number.isNaN(date.getTime())) return dateStr;
        return date.toLocaleDateString("en-GB", {
            timeZone: "Asia/Karachi",
            weekday: "short",
            day: "numeric",
            month: "short",
            year: "numeric",
        });
    }

    _resolveScheduleVisitDate(sched) {
        if (sched.occurrenceDate) return sched.occurrenceDate;
        const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Karachi" });
        const todayDow = parseInt(this._pktWeekdayForDate(today), 10);
        const target = parseInt(sched.day_raw, 10);
        if (Number.isNaN(target)) return today;
        const back = (todayDow - target + 7) % 7;
        if (!back) return today;
        const date = new Date(`${today}T12:00:00+05:00`);
        date.setTime(date.getTime() - back * 86400000);
        return date.toLocaleDateString("en-CA", { timeZone: "Asia/Karachi" });
    }

    _shopClosedNotes(notes) {
        return /shop\s*closed/i.test(notes || "");
    }

    _classifyScheduleVisit(row) {
        const shopClosed = row.visitOutcome === "no_order" && this._shopClosedNotes(row.notes);
        let outcomeKey = "not_visited";
        let outcomeLabel = "Not Visited";
        if (row.visitOutcome === "order") {
            outcomeKey = "order";
            outcomeLabel = "Order";
        } else if (shopClosed) {
            outcomeKey = "shop_closed";
            outcomeLabel = "Shop Closed";
        } else if (row.visitOutcome === "no_order") {
            outcomeKey = "no_order";
            outcomeLabel = "No Order";
        } else if (row.visitOutcome === "incomplete") {
            outcomeKey = "incomplete";
            outcomeLabel = "Incomplete";
        } else if (row.visitOutcome === "undone") {
            outcomeKey = "undone";
            outcomeLabel = "Undone";
        } else if (row.visitState === "in_progress" || row.visitOutcome === "none" || row.taskState === "in_progress") {
            outcomeKey = "in_progress";
            outcomeLabel = "In Progress";
        }
        const completion = (outcomeKey === "order" || outcomeKey === "no_order" || outcomeKey === "shop_closed")
            ? "complete"
            : "incomplete";
        return { outcomeKey, outcomeLabel, completion };
    }

    async loadScheduleVisits(sched) {
        const token = ++this._scheduleVisitLoad;
        this.state.scheduleVisitsLoading = true;
        this.state.scheduleVisits = [];
        try {
            if (!sched || !sched.bookerId || !sched.routeId || !sched.visitDate) {
                return;
            }
            const tasks = await this.orm.searchRead(
                "shahtaj.visit.task",
                [
                    ["order_booker_id", "=", sched.bookerId],
                    ["route_id", "=", sched.routeId],
                    ["scheduled_date", "=", sched.visitDate],
                    ["task_kind", "=", "order_booker"],
                    ["state", "!=", "cancelled"],
                ],
                ["shop_id", "state", "visit_id", "notes", "scheduled_date"],
                { limit: 500, order: "shop_id" },
            );
            if (token !== this._scheduleVisitLoad) return;
            const visitIds = [...new Set(tasks.map((task) => this._m2oId(task.visit_id)).filter(Boolean))];
            const visitsById = {};
            if (visitIds.length) {
                const visits = await this.orm.read(
                    "shahtaj.visit",
                    visitIds,
                    [
                        "started_at", "ended_at", "state", "outcome", "duration_minutes",
                        "order_amount", "notes", "sale_order_id", "shop_name",
                    ],
                );
                visits.forEach((visit) => { visitsById[visit.id] = visit; });
            }
            if (token !== this._scheduleVisitLoad) return;
            if (!this.state.selectedSchedule || this.state.selectedSchedule.id !== sched.id) return;
            const rows = tasks.map((task) => {
                const visit = visitsById[this._m2oId(task.visit_id)] || null;
                const notes = ((visit && visit.notes) || task.notes || "").trim();
                const statusState = visit ? visit.state : task.state;
                const base = {
                    id: task.id,
                    shop: (visit && visit.shop_name) || (task.shop_id ? task.shop_id[1] : "Unknown shop"),
                    checkIn: visit && visit.started_at ? (this.formatUtcToPkt(visit.started_at) || "—") : "—",
                    checkInSort: visit && visit.started_at ? visit.started_at : "",
                    statusState,
                    statusLabel: VISIT_STATE_LABELS[statusState] || statusState || "—",
                    taskState: task.state,
                    visitId: visit ? visit.id : false,
                    visitState: visit ? visit.state : "",
                    visitOutcome: visit ? visit.outcome : "",
                    durationLabel: !visit
                        ? "—"
                        : (visit.state === "in_progress"
                            ? "Active"
                            : (visit.duration_minutes ? `${Number(visit.duration_minutes).toFixed(1)} min` : "—")),
                    orderAmount: visit ? (visit.order_amount || 0) : 0,
                    orderLabel: this._formatRs(visit ? (visit.order_amount || 0) : 0),
                    orderName: visit && visit.sale_order_id ? visit.sale_order_id[1] : "",
                    notes,
                };
                return { ...base, ...this._classifyScheduleVisit(base) };
            });
            rows.sort((a, b) => {
                if (a.checkInSort && b.checkInSort) return a.checkInSort < b.checkInSort ? 1 : -1;
                if (a.checkInSort) return -1;
                if (b.checkInSort) return 1;
                return a.shop.localeCompare(b.shop);
            });
            this.state.scheduleVisits = rows;
        } catch (error) {
            if (token !== this._scheduleVisitLoad) return;
            this.notification.add(
                "Failed to load shop visits: " + (error.data?.message || error.message),
                { type: "danger" },
            );
        } finally {
            if (token === this._scheduleVisitLoad) {
                this.state.scheduleVisitsLoading = false;
            }
        }
    }

    async loadBookerDayOrders(sched) {
        const token = ++this._bookerDayOrderLoad;
        this.state.bookerDayOrdersLoading = true;
        this.state.bookerDayOrders = [];
        this.state.bookerDayTotalValue = 0;
        this.state.bookerDayTotalWeightKg = 0;
        this.state.bookerDayParties = [];
        this.state.bookerDayProducts = [];
        this.state.bookerDayPartyCount = 0;
        this.state.bookerDayProductCount = 0;
        try {
            if (!sched || !sched.bookerId || !sched.visitDate) {
                return;
            }
            const summary = await this.orm.call(
                "sale.order",
                "shahtaj_booker_day_order_summary",
                [sched.bookerId, sched.visitDate],
            );
            if (token !== this._bookerDayOrderLoad) return;
            if (!this.state.selectedSchedule || this.state.selectedSchedule.id !== sched.id) return;
            const orders = (summary && summary.orders) || [];
            this.state.bookerDayOrders = orders.map((row) => ({
                id: row.id,
                name: row.name || "",
                shop: row.shop || "—",
                shopId: row.shop_id || false,
                dateLabel: row.date_order ? this.formatBookerDayDate(row.date_order) : "—",
                state: row.state || "",
                stateLabel: this.bookerDayOrderStateLabel(row.state),
                amount: row.amount_total || 0,
                amountLabel: this._formatRs(row.amount_total || 0),
                weightKg: row.weight_kg || 0,
                weightLabel: this.formatBookerDayWeight(row.weight_kg || 0),
                source: row.source || "",
                sourceLabel: row.source_label || "—",
                isWalkIn: !!row.is_walk_in,
                enteredBy: row.entered_by || "",
            }));
            this.state.bookerDayTotalValue = summary.total_value || 0;
            this.state.bookerDayTotalWeightKg = summary.total_weight_kg || 0;
            this.state.bookerDayParties = ((summary && summary.parties) || []).map((party) => ({
                shopId: party.shop_id || false,
                shop: party.shop || "—",
                isWalkIn: !!party.is_walk_in,
                orderCount: party.order_count || 0,
                productCount: party.product_count || 0,
                weightKg: party.weight_kg || 0,
                weightLabel: this.formatBookerDayWeight(party.weight_kg || 0),
                products: (party.products || []).map((product) => ({
                    productId: product.product_id,
                    product: product.product || "—",
                    qty: product.qty || 0,
                    uom: product.uom || "",
                    qtyLabel: this.formatBookerDayQty(product.qty || 0, product.uom || ""),
                    weightKg: product.weight_kg || 0,
                    weightLabel: this.formatBookerDayWeight(product.weight_kg || 0),
                })),
            }));
            this.state.bookerDayProducts = ((summary && summary.products) || []).map((product) => ({
                productId: product.product_id,
                product: product.product || "—",
                qty: product.qty || 0,
                uom: product.uom || "",
                qtyLabel: this.formatBookerDayQty(product.qty || 0, product.uom || ""),
                weightKg: product.weight_kg || 0,
                weightLabel: this.formatBookerDayWeight(product.weight_kg || 0),
                partyCount: product.party_count || 0,
                parties: (product.parties || []).map((party) => ({
                    shopId: party.shop_id || false,
                    shop: party.shop || "—",
                    isWalkIn: !!party.is_walk_in,
                    qty: party.qty || 0,
                    qtyLabel: this.formatBookerDayQty(party.qty || 0, product.uom || ""),
                    weightLabel: this.formatBookerDayWeight(party.weight_kg || 0),
                })),
            }));
            this.state.bookerDayPartyCount = summary.party_count || this.state.bookerDayParties.length;
            this.state.bookerDayProductCount = summary.product_count || this.state.bookerDayProducts.length;
        } catch (error) {
            if (token !== this._bookerDayOrderLoad) return;
            this.notification.add(
                "Failed to load daily orders: " + (error.data?.message || error.message),
                { type: "danger" },
            );
        } finally {
            if (token === this._bookerDayOrderLoad) {
                this.state.bookerDayOrdersLoading = false;
            }
        }
    }
}

BookersPerformance.template = "shahtaj_oil.OperationsBookersPerformance";
