/** @odoo-module **/

import { Component, useState, onWillStart, onMounted, onWillUnmount, useEffect, useRef, onWillUpdateProps } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { ConfirmModal } from "../confirm_modal";
import { hasFinancialAccess, shahtajCompanyDomain, shahtajShopDomain } from "../../shahtaj_access";
import { printFilter, printListPdf } from "../../shahtaj_list_export";
import { filterOptionValue, setScalarFilter } from "../../shahtaj_filter_ui";
import { applyTerritoryDashboardToState, getTerritoryDashboard } from "./territory_cache";
import { ensureLeaflet } from "../../shahtaj_leaflet";
import { RouteFilter } from "./route_filter";

export class TerritoryBase extends Component {
    static props = {
        requestedSubTab: { type: String, optional: true },
        refreshNonce: { type: Number, optional: true },
        onRefreshSettled: { type: Function, optional: true },
        previousSubTab: { type: String, optional: true },
        onBack: { type: Function, optional: true },
        requestedShopStatus: { type: String, optional: true },
        requestedShopRegisteredOn: { type: String, optional: true },
        requestedShopRegistrar: { type: String, optional: true },
        requestedOpenShopId: { type: [Number, Boolean], optional: true },
        requestedOpenShopNonce: { type: Number, optional: true },
    };
    static components = { ConfirmModal, RouteFilter };
    
    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.action = useService("action");
        this.mapRef = useRef("mapContainer");
        this.mapInstance = null;
        this._listFetchToken = 0;
        // Universal items per page shared across Zones, Routes, and Shops
        const ITEMS_PER_PAGE = 50;
        this.state = useState({
           activeSubTab: this.props.requestedSubTab || 'areas', 
           previousSubTab: 'areas',
            
            showAreaForm: false,
            showRouteForm: false,
            showShopForm: false,
            selectedShopDetails: null,
            isRefreshingShopDetails: false,
            shopImagePreview: { open: false, key: "" },
            shopCategoryEdit: 'credit',
            shopActionMenuId: null,
            isResettingShopVerification: false,

            editingAreaId: null,
            editingRouteId: null,
            editingShopId: null,

            // --- Search & Filter States ---
            areaSearchQuery: '',
            areaFilterStatus: 'all',

            routeSearchQuery: '',
            routeFilterStatus: 'all',

            shopSearchQuery: '',
            shopFilterCategory: 'all',
            shopFilterStatus: this.props.requestedShopStatus || 'all',
            shopFilterVerified: 'all',
            shopFilterBooker: 'all',
            shopFilterRegisteredOn: this.props.requestedShopRegisteredOn || '',
            shopFilterRegistrar: this.props.requestedShopRegistrar || 'all',
            shopFilterRoute: 'all',
            shopFilterRouteName: '',
            routeFilterZone: 'all',  
            bookers: [],
            // Custom Modal State
            confirmModal: {
                isOpen: false,
                title: '',
                message: '',
                onConfirm: null,
                onSecondary: null,
                confirmLabel: 'OK',
                cancelLabel: 'Cancel',
                confirmClass: 'btn btn-danger ms-2 fw-bold px-4',
                secondaryLabel: '',
            },
            isLoading: false,
            isSavingArea: false,
            isSavingRoute: false,
            isSavingRouteZone: false,
            isSavingShopCategory: false,
            isTogglingArchive: false,

            areaForm: { name: '', is_active: true },
            routeForm: { name: '', zone_id: '', is_active: true }, 
            shopForm: { 
                name: '', owner_name: '', owner_phone: '', owner_cnic_number: '', address: '',
                shopCategory: 'cash',
                creditLimit: '', legacyBalance: '', outstandingBalance: '',
                owner_cnic_front: null, owner_cnic_back: null, 
                owner_photo: null, shop_exterior_photo: null,
                preview_owner_cnic_front: null, preview_owner_cnic_back: null, 
                preview_owner_photo: null, preview_shop_exterior_photo: null
            },

            areas: [],
            routes: [],
            shops: [],
            // --- NEW: Backend Pagination & Loading ---
            itemsPerPage: ITEMS_PER_PAGE,
            isLoadingList: false,
            isPrintingShops: false,
            searchTimeout: null,
            tableAreas: [],
            tableRoutes: [],
            tableShops: [],
            totalAssignedShops: 0,
            selectedRouteDetails: null,
            routeChecklistSearchQuery: '',
            tableRouteChecklist: [],
            showAddShopModal: false,
            addShopSearchQuery: '',
            tableAddShopCandidates: [],
            addShopSelectedIds: {},
            isLoadingAddShops: false,
            isAddingShops: false,
            shopRouteSearchQuery: '',
            showAddRouteModal: false,
            addRouteSearchQuery: '',
            tableAddRouteCandidates: [],
            addRouteSelectedIds: {},
            isLoadingAddRoutes: false,
            isAddingRoutes: false,
            returnToShopDetailsAfterEdit: null,
            pagination: {
                areas: { page: 1, limit: ITEMS_PER_PAGE, total: 0 },
                routes: { page: 1, limit: ITEMS_PER_PAGE, total: 0 },
                shops: { page: 1, limit: ITEMS_PER_PAGE, total: 0 },
                routeChecklist: { page: 1, limit: ITEMS_PER_PAGE, total: 0 },
                addShops: { page: 1, limit: ITEMS_PER_PAGE, total: 0 },
                addRoutes: { page: 1, limit: ITEMS_PER_PAGE, total: 0 },
                shopRoutes: { page: 1, limit: ITEMS_PER_PAGE, total: 0 },
            },
            
        });
        // Universal Debouncer
        this.debounceSearch = (func, wait) => {
            return (...args) => {
                clearTimeout(this.state.searchTimeout);
                this.state.searchTimeout = setTimeout(() => func.apply(this, args), wait);
            };
        };
        this.debouncedFetchActiveList = this.debounceSearch(() => this.fetchActiveList(), 400);
        this.debouncedFetchRouteChecklist = this.debounceSearch(() => this.fetchRouteChecklist(), 400);
        this.debouncedFetchAddShopCandidates = this.debounceSearch(() => this.fetchAddShopCandidates(), 400);
        this.debouncedFetchAddRouteCandidates = this.debounceSearch(() => this.fetchAddRouteCandidates(), 400);

        onWillStart(async () => {
            await this.fetchDashboardData({ force: false });
            await this.fetchActiveList(); // Force the paginator to run on initial load
            await this._openRequestedShopDetails(this.props);
        });
        this._onShopDetailsVisibility = () => {
            if (
                document.visibilityState === 'visible'
                && this.state.activeSubTab === 'shops'
                && this.state.selectedShopDetails?.id
            ) {
                this.refreshShopDetails({ soft: true, silent: true });
            }
        };
        onMounted(() => {
            document.addEventListener('visibilitychange', this._onShopDetailsVisibility);
        });
        onWillUnmount(() => {
            document.removeEventListener('visibilitychange', this._onShopDetailsVisibility);
        });
        onWillUpdateProps((nextProps) => {
            const shopChanged = this._shopNavChanged(nextProps);
            if (shopChanged) {
                this._applyShopNav(nextProps);
                this.state.pagination.shops.page = 1;
            }
            const subChanged = nextProps.requestedSubTab && nextProps.requestedSubTab !== this.props.requestedSubTab;
            if (subChanged) {
                this.setSubTab(nextProps.requestedSubTab);
            } else if (shopChanged && this.state.activeSubTab === 'shops') {
                this.fetchActiveList();
            }
            if (nextProps.refreshNonce !== undefined && nextProps.refreshNonce !== this.props.refreshNonce) {
                this.reloadFromRefresh().finally(() => {
                    if (this.props.onRefreshSettled) {
                        this.props.onRefreshSettled();
                    }
                });
            }
            const openShopChanged = (nextProps.requestedOpenShopNonce || 0) !== (this.props.requestedOpenShopNonce || 0)
                && nextProps.requestedOpenShopId;
            if (openShopChanged) {
                this._openRequestedShopDetails(nextProps);
            }
        });

        useEffect(() => {
            let cancelled = false;
            if (this.mapInstance) {
                this.mapInstance.remove();
                this.mapInstance = null;
            }

            const mapEl = this.mapRef.el;
            const shop = this.state.selectedShopDetails;

            if (mapEl && shop && shop.partner_latitude && shop.partner_longitude) {
                ensureLeaflet().then((L) => {
                    if (cancelled || !mapEl.isConnected) {
                        return;
                    }
                    this.mapInstance = L.map(mapEl).setView([shop.partner_latitude, shop.partner_longitude], 16);
                    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
                        maxZoom: 19,
                        attribution: '© OpenStreetMap'
                    }).addTo(this.mapInstance);
                    L.marker([shop.partner_latitude, shop.partner_longitude])
                        .addTo(this.mapInstance)
                        .bindPopup(`<b>${shop.name}</b><br/>${shop.owner_name}`)
                        .openPopup();
                }).catch((error) => {
                    console.warn("Leaflet library failed to load.", error);
                });
            }

            return () => {
                cancelled = true;
                if (this.mapInstance) {
                    this.mapInstance.remove();
                    this.mapInstance = null;
                }
            };
        }, () => [this.mapRef.el, this.state.selectedShopDetails]);
    }
    // --- UNIVERSAL PAGINATION HANDLERS ---
    onSearchInput(tabName) {
        this.state.pagination[tabName].page = 1; 
        this.debouncedFetchActiveList();
    }

    onFilterChange(tabName) {
        this.state.pagination[tabName].page = 1;
        this.fetchActiveList(); 
    }

    onRouteFilterField(field, ev) {
        setScalarFilter(this.state, field, ev.target.value);
        this.onFilterChange("routes");
    }

    onRouteSearchInput(ev) {
        this.state.routeSearchQuery = ev.target.value;
        this.onSearchInput("routes");
    }

    filterOptionValue(id) {
        return filterOptionValue(id);
    }

    clearFilters(listKey) {
        if (listKey === "areas") {
            this.state.areaSearchQuery = "";
            this.state.areaFilterStatus = "all";
            this.state.pagination.areas.page = 1;
            this.state.tableAreas = [];
        } else if (listKey === "routes") {
            this.state.routeSearchQuery = "";
            this.state.routeFilterStatus = "all";
            this.state.routeFilterZone = "all";
            this.state.pagination.routes.page = 1;
            this.state.tableRoutes = [];
        } else if (listKey === "shops") {
            this.state.shopSearchQuery = "";
            this.state.shopFilterCategory = "all";
            this.state.shopFilterStatus = "all";
            this.state.shopFilterVerified = "all";
            this.state.shopFilterBooker = "all";
            this.state.shopFilterRegisteredOn = "";
            this.state.shopFilterRegistrar = "all";
            this.state.shopFilterRoute = "all";
            this.state.shopFilterRouteName = "";
            this.state.pagination.shops.page = 1;
            this.state.tableShops = [];
        } else {
            return;
        }
        this.fetchActiveList();
    }

    onShopRouteFilterSelect(routeId, routeName) {
        this.state.shopFilterRoute = routeId || "all";
        if (!routeId || routeId === "all") {
            this.state.shopFilterRouteName = "";
        } else if (routeId === "unassigned") {
            this.state.shopFilterRouteName = "Unassigned Only";
        } else {
            this.state.shopFilterRouteName = routeName || "";
        }
        this.onFilterChange("shops");
    }

    _applyShopNav(props) {
        this.state.shopFilterStatus = props.requestedShopStatus || 'all';
        this.state.shopFilterRegisteredOn = props.requestedShopRegisteredOn || '';
        this.state.shopFilterRegistrar = props.requestedShopRegistrar || 'all';
    }

    _shopNavChanged(nextProps) {
        return (nextProps.requestedShopStatus || 'all') !== (this.props.requestedShopStatus || 'all')
            || (nextProps.requestedShopRegisteredOn || '') !== (this.props.requestedShopRegisteredOn || '')
            || (nextProps.requestedShopRegistrar || 'all') !== (this.props.requestedShopRegistrar || 'all');
    }

    _pktDateToUtcBounds(dateStr) {
        const start = new Date(`${dateStr}T00:00:00+05:00`);
        const end = new Date(`${dateStr}T23:59:59+05:00`);
        const toOdooUtc = (d) => d.toISOString().slice(0, 19).replace("T", " ");
        return { start: toOdooUtc(start), end: toOdooUtc(end) };
    }

    _shopsListDomain() {
        const domain = shahtajShopDomain([['active', '=', true]]);
        if (this.state.shopSearchQuery) {
            domain.push('|', ['name', 'ilike', this.state.shopSearchQuery], ['owner_name', 'ilike', this.state.shopSearchQuery]);
        }
        if (this.state.shopFilterCategory !== 'all') {
            domain.push(['shahtaj_shop_category', '=', this.state.shopFilterCategory]);
        }
        if (this.state.shopFilterStatus !== 'all') {
            domain.push(['shop_approval_state', '=', this.state.shopFilterStatus]);
        }
        if (this.state.shopFilterVerified !== 'all') {
            if (this.state.shopFilterVerified === 'verified') {
                domain.push(['shahtaj_visit_tag', '=', 'visited']);
            } else {
                domain.push(['shahtaj_visit_tag', '!=', 'visited']);
            }
        }
        if (this.state.shopFilterBooker !== 'all') {
            domain.push(['registered_by_id', '=', parseInt(this.state.shopFilterBooker)]);
        }
        if (this.state.shopFilterRoute !== 'all') {
            if (this.state.shopFilterRoute === 'unassigned') {
                domain.push(['route_ids', '=', false]);
            } else {
                domain.push(['route_ids', 'in', [parseInt(this.state.shopFilterRoute)]]);
            }
        }
        if (this.state.shopFilterRegistrar === 'order_booker') {
            domain.push(['registered_by_id', '!=', false]);
            domain.push(['registered_by_id.shahtaj_is_order_booker', '=', true]);
        }
        if (this.state.shopFilterRegisteredOn) {
            const bounds = this._pktDateToUtcBounds(this.state.shopFilterRegisteredOn);
            domain.push(['create_date', '>=', bounds.start]);
            domain.push(['create_date', '<=', bounds.end]);
        }
        return domain;
    }

    _lookupName(list, id) {
        const row = (list || []).find((item) => String(item.id) === String(id));
        return row ? row.name : "";
    }

    async printShops() {
        if (this.state.isPrintingShops) return;
        this.state.isPrintingShops = true;
        try {
            const records = await this.orm.searchRead(
                "res.partner",
                this._shopsListDomain(),
                ["name", "owner_name", "phone", "registered_by_id", "shahtaj_visit_tag", "shahtaj_shop_category", "shop_approval_state", "credit_limit", "outstanding_balance"],
                { order: "id desc" }
            );
            if (!records.length) {
                this.notification.add("No shops match the current filters.", { type: "warning" });
                return;
            }
            const categoryLabels = { cash: "Cash Only", credit: "Credit Only" };
            const statusLabels = { approved: "Approved", pending: "Pending Review", rejected: "Rejected" };
            const verifiedLabels = { verified: "On-site Verified", unverified: "Not Verified" };
            const routeLabel = this.state.shopFilterRoute === "unassigned"
                ? "Unassigned Only"
                : (this.state.shopFilterRouteName || this._lookupName(this.state.routes, this.state.shopFilterRoute));
            await printListPdf(this.orm, this.action, {
                title: "Registered Shops",
                filters: [
                    printFilter("Search", this.state.shopSearchQuery),
                    printFilter("Type", categoryLabels[this.state.shopFilterCategory]),
                    printFilter("Status", statusLabels[this.state.shopFilterStatus]),
                    printFilter("Verification", verifiedLabels[this.state.shopFilterVerified]),
                    printFilter("Registered On", this.state.shopFilterRegisteredOn),
                    printFilter("Registrar", this.state.shopFilterRegistrar === "order_booker" ? "Order bookers" : ""),
                    printFilter("Order Booker", this._lookupName(this.state.bookers, this.state.shopFilterBooker)),
                    printFilter("Route", this.state.shopFilterRoute === "all" ? "" : routeLabel),
                ],
                columns: ["Shop", "Shop ID", "Owner", "Phone", "Registered By", "Registered By ID", "On-site Verified", "Category", "Status", "Credit Limit", "Outstanding Balance"],
                rows: records.map((shop) => {
                    const cash = shop.shahtaj_shop_category === "cash";
                    const registeredBy = shop.registered_by_id ? shop.registered_by_id[1] : "";
                    const registeredById = shop.registered_by_id ? shop.registered_by_id[0] : "";
                    return [
                        shop.name || "",
                        shop.id,
                        shop.owner_name || "N/A",
                        shop.phone || "N/A",
                        registeredBy,
                        registeredById,
                        shop.shahtaj_visit_tag === "visited" ? "Verified" : "Not Verified",
                        cash ? "Cash" : "Credit",
                        (shop.shop_approval_state || "").toUpperCase(),
                        cash ? "N/A" : `Rs. ${(shop.credit_limit || 0).toLocaleString()}`,
                        `Rs. ${(shop.outstanding_balance || 0).toLocaleString()}`,
                    ];
                }),
            });
        } catch (error) {
            this.notification.add(error?.data?.message || error?.message || "Print failed.", { type: "danger" });
        } finally {
            this.state.isPrintingShops = false;
        }
    }

    changePage(tabName, direction) {
        const pag = this.state.pagination[tabName];
        const newPage = pag.page + direction;
        const maxPage = Math.max(1, Math.ceil(pag.total / pag.limit));
        
        if (newPage >= 1 && newPage <= maxPage) {
            pag.page = newPage;
            this.fetchActiveList();
        }
    }

    // --- THE BACKEND DATA ENGINE ---
    async fetchActiveList() {
        const tab = this.state.activeSubTab;
        if (!['areas', 'routes', 'shops'].includes(tab)) return;

        const fetchToken = ++this._listFetchToken;
        this.state.isLoadingList = true;
        try {
            const pag = this.state.pagination[tab];
            let domain = [];
            let model = '';
            let fields = [];
            let targetState = '';

            if (tab === 'areas') {
                model = 'shahtaj.zone';
                fields = ["id", "name", "active", "route_count"];
                targetState = 'tableAreas';
                domain = shahtajCompanyDomain([['active', '=', true]]);
                if (this.state.areaSearchQuery) domain.push(['name', 'ilike', this.state.areaSearchQuery]);
            } 
            else if (tab === 'routes') {
                model = 'shahtaj.route';
                fields = ["id", "name", "zone_id", "shop_count", "unassigned_shop_count", "active"];
                targetState = 'tableRoutes';
                domain = shahtajCompanyDomain([['active', '=', true]]);
                if (this.state.routeSearchQuery) domain.push(['name', 'ilike', this.state.routeSearchQuery]);
                if (this.state.routeFilterZone !== 'all') domain.push(['zone_id', '=', parseInt(this.state.routeFilterZone)]);
            } 
            else if (tab === 'shops') {
                model = 'res.partner';
                fields = ["id", "name", "owner_name", "phone", "route_ids", "shahtaj_route_tag", "shop_approval_state", "shahtaj_shop_category", "registered_by_id", "active", "shahtaj_visit_tag"];
                targetState = 'tableShops';
                domain = this._shopsListDomain();
            }

            const requests = [
                this.orm.searchCount(model, domain),
                this.orm.searchRead(model, domain, fields, { limit: pag.limit, offset: (pag.page - 1) * pag.limit, order: "id desc" }),
            ];
            if (tab === 'routes') {
                const assignedDomain = shahtajShopDomain([
                    ['active', '=', true],
                    ['shop_approval_state', '=', 'approved'],
                    ['route_ids', '!=', false],
                ]);
                if (this.state.routeFilterZone !== 'all') {
                    assignedDomain.push(['route_ids.zone_id', '=', parseInt(this.state.routeFilterZone)]);
                }
                requests.push(this.orm.searchCount('res.partner', assignedDomain));
            }

            const [total, records, assignedShops] = await Promise.all(requests);

            if (fetchToken !== this._listFetchToken) {
                return;
            }

            this.state.pagination[tab].total = total;
            this.state[targetState] = records;
            if (tab === 'routes') {
                this.state.totalAssignedShops = assignedShops || 0;
            }

        } catch (error) {
            this.notification.add("Failed to fetch data: " + (error.data?.message || error.message), { type: "danger" });
        } finally {
            if (fetchToken === this._listFetchToken) {
                this.state.isLoadingList = false;
            }
        }
    }
    async refreshData() {
        await this.reloadFromRefresh();
    }
    // Custom Modal Controller
    showConfirm(title, message, onConfirmCallback, options = {}) {
        this.state.confirmModal = {
            isOpen: true,
            title,
            message,
            confirmLabel: options.confirmLabel || 'OK',
            cancelLabel: options.cancelLabel || 'Cancel',
            confirmClass: options.confirmClass || 'btn btn-danger ms-2 fw-bold px-4',
            secondaryLabel: options.secondaryLabel || '',
            onSecondary: options.onSecondary
                ? async () => {
                    try {
                        await options.onSecondary();
                    } finally {
                        this.state.confirmModal.isOpen = false;
                    }
                }
                : null,
            onConfirm: async () => {
                try {
                    await onConfirmCallback();
                } finally {
                    this.state.confirmModal.isOpen = false;
                }
            },
        };
    }

 closeConfirm() {
     this.state.confirmModal.isOpen = false;
 }

    // --- Dynamic Search & Filter Getters ---
  get displayAreas() {
        return this.state.areas.filter(area => area.active && area.name.toLowerCase().includes(this.state.areaSearchQuery.toLowerCase()));
    }

    get displayRoutes() {
        return this.state.routes.filter(route => route.active && route.name.toLowerCase().includes(this.state.routeSearchQuery.toLowerCase()));
    }

    get displayShops() {
        return this.state.shops.filter(shop => {
            if (!shop.active) return false;
            
            const query = this.state.shopSearchQuery.toLowerCase();
            const searchMatch = shop.name.toLowerCase().includes(query) || (shop.owner_name || '').toLowerCase().includes(query);
            const categoryMatch = this.state.shopFilterCategory !== 'all' ? shop.shahtaj_shop_category === this.state.shopFilterCategory : true;
            const statusMatch = this.state.shopFilterStatus !== 'all' ? shop.shop_approval_state === this.state.shopFilterStatus : true;
            const verifiedMatch = this.state.shopFilterVerified !== 'all'
                ? (this.state.shopFilterVerified === 'verified' ? shop.shahtaj_visit_tag === 'visited' : shop.shahtaj_visit_tag !== 'visited')
                : true;

            return searchMatch && categoryMatch && statusMatch && verifiedMatch;
        });
    }

    get hasFinancialAccess() {
        return hasFinancialAccess();
    }

    // Custom Modal Controller
    showConfirm(title, message, onConfirmCallback, options = {}) {
        this.state.confirmModal = {
            isOpen: true,
            title,
            message,
            confirmLabel: options.confirmLabel || 'OK',
            cancelLabel: options.cancelLabel || 'Cancel',
            confirmClass: options.confirmClass || 'btn btn-danger ms-2 fw-bold px-4',
            secondaryLabel: options.secondaryLabel || '',
            onSecondary: options.onSecondary
                ? async () => {
                    try {
                        await options.onSecondary();
                    } finally {
                        this.state.confirmModal.isOpen = false;
                    }
                }
                : null,
            onConfirm: async () => {
                try {
                    await onConfirmCallback();
                } finally {
                    this.state.confirmModal.isOpen = false;
                }
            },
        };
    }

 closeConfirm() {
     this.state.confirmModal.isOpen = false;
 }

    // --- Dynamic Search & Filter Getters ---
  get displayAreas() {
        return this.state.areas.filter(area => area.active && area.name.toLowerCase().includes(this.state.areaSearchQuery.toLowerCase()));
    }

    get displayRoutes() {
        return this.state.routes.filter(route => route.active && route.name.toLowerCase().includes(this.state.routeSearchQuery.toLowerCase()));
    }

    get displayShops() {
        return this.state.shops.filter(shop => {
            if (!shop.active) return false;
            
            const query = this.state.shopSearchQuery.toLowerCase();
            const searchMatch = shop.name.toLowerCase().includes(query) || (shop.owner_name || '').toLowerCase().includes(query);
            const categoryMatch = this.state.shopFilterCategory !== 'all' ? shop.shahtaj_shop_category === this.state.shopFilterCategory : true;
            const statusMatch = this.state.shopFilterStatus !== 'all' ? shop.shop_approval_state === this.state.shopFilterStatus : true;
            const verifiedMatch = this.state.shopFilterVerified !== 'all'
                ? (this.state.shopFilterVerified === 'verified' ? shop.shahtaj_visit_tag === 'visited' : shop.shahtaj_visit_tag !== 'visited')
                : true;

            return searchMatch && categoryMatch && statusMatch && verifiedMatch;
        });
    }

    // --- Data Fetching Logic (areas/routes/shops in parallel) ---
    async fetchDashboardData({ force = true } = {}) {
        const data = await getTerritoryDashboard(this.orm, { force });
        applyTerritoryDashboardToState(this.state, data);
    }

    async reloadFromRefresh() {
        this.state.isLoading = true;
        try {
            await this.fetchDashboardData({ force: true });
            await this.fetchActiveList();
        } finally {
            this.state.isLoading = false;
        }
    }
    setSubTab(tabName) {
        if (tabName === 'archive' && this.state.activeSubTab !== 'archive') {
            this.state.previousSubTab = this.state.activeSubTab;
        }
        
        this.state.activeSubTab = tabName;
        this.cancelForms();
        this.state.selectedShopDetails = null;
        this.closeRouteDetails();
        this.closeShopActionMenu();

        // Trigger the paginator when swapping tabs
        if (['areas', 'routes', 'shops'].includes(tabName)) {
            this.state.pagination[tabName].page = 1;
            this.fetchActiveList();
        }
    }
    // --- ROUTE DETAIL & CHECKLIST LOGIC ---
    async viewRouteDetails(route) {
        this.state.selectedRouteDetails = { 
            ...route, 
            edit_zone_id: route.zone_id ? route.zone_id[0] : '' 
        };
        this.state.pagination.routeChecklist.page = 1;
        this.state.routeChecklistSearchQuery = '';
        await this.fetchRouteChecklist();
    }
    
    closeRouteDetails() {
        this.closeAddShopModal();
        this.state.selectedRouteDetails = null;
    }

    async saveRouteZone() {
        if (this.state.isSavingRouteZone || !this.state.selectedRouteDetails) {
            return;
        }
        const zoneId = parseInt(this.state.selectedRouteDetails.edit_zone_id, 10);
        const zone = this.state.areas.find((a) => a.id === zoneId);
        if (!zone || !zone.active) {
            this.notification.add(
                "Select an active zone. Archived zones cannot be used.",
                { type: "warning" },
            );
            return;
        }
        this.state.isSavingRouteZone = true;
        try {
            await this.orm.write("shahtaj.route", [this.state.selectedRouteDetails.id], {
                zone_id: zoneId
            });
            this.notification.add("Route zone updated.", { type: "success" });
            await this.fetchActiveList(); // Refresh lists
            
            // Update local state for immediate UI reflection
            this.state.selectedRouteDetails.zone_id = [zone.id, zone.name];
        } catch (error) {
            this.notification.add("Failed to update route: " + (error.data?.message || error.message), { type: "danger" });
        } finally {
            this.state.isSavingRouteZone = false;
        }
    }

    async fetchRouteChecklist() {
        if (!this.state.selectedRouteDetails) return;
        this.state.isLoadingList = true;
        try {
            const pag = this.state.pagination.routeChecklist;
            const routeId = this.state.selectedRouteDetails.id;
            // Assigned shops on this route only.
            let domain = shahtajShopDomain([
                ['active', '=', true],
                ['shop_approval_state', '=', 'approved'],
                ['route_ids', 'in', [routeId]],
            ]);

            if (this.state.routeChecklistSearchQuery) {
                domain.push('|', ['name', 'ilike', this.state.routeChecklistSearchQuery], ['owner_name', 'ilike', this.state.routeChecklistSearchQuery]);
            }

            const [total, records] = await Promise.all([
                this.orm.searchCount('res.partner', domain),
                this.orm.searchRead(
                    'res.partner',
                    domain,
                    ["id", "name", "owner_name"],
                    { limit: pag.limit, offset: (pag.page - 1) * pag.limit, order: "name asc" },
                ),
            ]);

            this.state.pagination.routeChecklist.total = total;
            this.state.tableRouteChecklist = records;

            const routeData = await this.orm.read('shahtaj.route', [routeId], ['shop_count', 'unassigned_shop_count']);
            if (routeData.length) {
                this.state.selectedRouteDetails.shop_count = routeData[0].shop_count;
                this.state.selectedRouteDetails.unassigned_shop_count = routeData[0].unassigned_shop_count;
            }
        } catch (error) {
            this.notification.add("Failed to fetch assigned shops: " + (error.data?.message || error.message), { type: "danger" });
        } finally {
            this.state.isLoadingList = false;
        }
    }

    get addShopSelectedCount() {
        return Object.keys(this.state.addShopSelectedIds || {}).filter(
            (id) => this.state.addShopSelectedIds[id],
        ).length;
    }

    get isAllAddShopPageSelected() {
        const rows = this.state.tableAddShopCandidates || [];
        if (!rows.length) {
            return false;
        }
        return rows.every((s) => this.state.addShopSelectedIds[s.id]);
    }

    openAddShopModal() {
        if (!this.state.selectedRouteDetails) {
            return;
        }
        this.state.showAddShopModal = true;
        this.state.addShopSearchQuery = '';
        this.state.addShopSelectedIds = {};
        this.state.pagination.addShops.page = 1;
        this.fetchAddShopCandidates();
    }

    closeAddShopModal() {
        this.state.showAddShopModal = false;
        this.state.addShopSearchQuery = '';
        this.state.tableAddShopCandidates = [];
        this.state.addShopSelectedIds = {};
        this.state.isLoadingAddShops = false;
        this.state.isAddingShops = false;
        this.state.pagination.addShops.page = 1;
        this.state.pagination.addShops.total = 0;
    }

    onAddShopSearchInput() {
        this.state.pagination.addShops.page = 1;
        this.debouncedFetchAddShopCandidates();
    }

    changeAddShopPage(direction) {
        const pag = this.state.pagination.addShops;
        const newPage = pag.page + direction;
        const maxPage = Math.max(1, Math.ceil(pag.total / pag.limit));
        if (newPage >= 1 && newPage <= maxPage) {
            pag.page = newPage;
            this.fetchAddShopCandidates();
        }
    }

    async fetchAddShopCandidates() {
        if (!this.state.selectedRouteDetails || !this.state.showAddShopModal) {
            return;
        }
        this.state.isLoadingAddShops = true;
        try {
            const pag = this.state.pagination.addShops;
            const routeId = this.state.selectedRouteDetails.id;
            let domain = shahtajShopDomain([
                ['active', '=', true],
                ['shop_approval_state', '=', 'approved'],
                ['route_ids', 'not in', [routeId]],
            ]);
            if (this.state.addShopSearchQuery) {
                domain.push(
                    '|',
                    ['name', 'ilike', this.state.addShopSearchQuery],
                    ['owner_name', 'ilike', this.state.addShopSearchQuery],
                );
            }
            const [total, records] = await Promise.all([
                this.orm.searchCount('res.partner', domain),
                this.orm.searchRead(
                    'res.partner',
                    domain,
                    ['id', 'name', 'owner_name'],
                    { limit: pag.limit, offset: (pag.page - 1) * pag.limit, order: 'name asc' },
                ),
            ]);
            this.state.pagination.addShops.total = total;
            this.state.tableAddShopCandidates = records;
        } catch (error) {
            this.notification.add(
                "Failed to load shops: " + (error.data?.message || error.message),
                { type: "danger" },
            );
        } finally {
            this.state.isLoadingAddShops = false;
        }
    }

    toggleAddShopSelection(shopId) {
        const next = { ...this.state.addShopSelectedIds };
        if (next[shopId]) {
            delete next[shopId];
        } else {
            next[shopId] = true;
        }
        this.state.addShopSelectedIds = next;
    }

    toggleSelectAllAddShopPage(ev) {
        const selectAll = ev.target.checked;
        const next = { ...this.state.addShopSelectedIds };
        for (const shop of this.state.tableAddShopCandidates) {
            if (selectAll) {
                next[shop.id] = true;
            } else {
                delete next[shop.id];
            }
        }
        this.state.addShopSelectedIds = next;
    }

    async confirmAddSelectedShops() {
        if (this.state.isAddingShops) {
            return;
        }
        const routeId = this.state.selectedRouteDetails && this.state.selectedRouteDetails.id;
        const shopIds = Object.keys(this.state.addShopSelectedIds)
            .filter((id) => this.state.addShopSelectedIds[id])
            .map((id) => parseInt(id, 10));
        if (!routeId || !shopIds.length) {
            this.notification.add("Select at least one shop to add.", { type: "warning" });
            return;
        }
        this.state.isAddingShops = true;
        try {
            await Promise.all(
                shopIds.map((shopId) => this.orm.write('res.partner', [shopId], {
                    route_ids: [[4, routeId]],
                })),
            );
            this.notification.add(
                `${shopIds.length} shop(s) added to this route.`,
                { type: "success" },
            );
            this.closeAddShopModal();
            await this.fetchRouteChecklist();
            await this.fetchActiveList();
        } catch (error) {
            this.notification.add(
                "Failed to add shops: " + (error.data?.message || error.message),
                { type: "danger" },
            );
        } finally {
            this.state.isAddingShops = false;
        }
    }

    removeShopFromRoute(shop) {
        if (!shop || !this.state.selectedRouteDetails) {
            return;
        }
        const routeId = this.state.selectedRouteDetails.id;
        const routeName = this.state.selectedRouteDetails.name || 'this route';
        this.state.confirmModal = {
            isOpen: true,
            title: 'Remove shop from route',
            message: `Remove "${shop.name}" from ${routeName}? The shop stays on any other routes.`,
            onConfirm: async () => {
                try {
                    await this.orm.write('res.partner', [shop.id], {
                        route_ids: [[3, routeId]],
                    });
                    this.notification.add("Shop removed from this route.", { type: "success" });
                    await this.fetchRouteChecklist();
                    await this.fetchActiveList();
                } catch (error) {
                    this.notification.add(
                        "Failed to remove shop: " + (error.data?.message || error.message),
                        { type: "danger" },
                    );
                } finally {
                    this.closeConfirm();
                }
            },
        };
    }

    get filteredShopRouteLines() {
        const lines = (this.state.selectedShopDetails && this.state.selectedShopDetails.route_lines) || [];
        const q = (this.state.shopRouteSearchQuery || '').trim().toLowerCase();
        if (!q) {
            return lines;
        }
        return lines.filter(
            (line) =>
                (line.route_name || '').toLowerCase().includes(q) ||
                (line.zone_name || '').toLowerCase().includes(q),
        );
    }

    get paginatedShopRouteLines() {
        const lines = this.filteredShopRouteLines;
        const pag = this.state.pagination.shopRoutes;
        const start = (pag.page - 1) * pag.limit;
        return lines.slice(start, start + pag.limit);
    }

    get addRouteSelectedCount() {
        return Object.keys(this.state.addRouteSelectedIds || {}).filter(
            (id) => this.state.addRouteSelectedIds[id],
        ).length;
    }

    get isAllAddRoutePageSelected() {
        const rows = this.state.tableAddRouteCandidates || [];
        if (!rows.length) {
            return false;
        }
        return rows.every((r) => this.state.addRouteSelectedIds[r.id]);
    }

    onShopRouteSearchInput() {
        this.state.pagination.shopRoutes.page = 1;
        this._syncShopRoutesPagination();
    }

    changeShopRoutePage(direction) {
        this._syncShopRoutesPagination();
        const pag = this.state.pagination.shopRoutes;
        const newPage = pag.page + direction;
        const maxPage = Math.max(1, Math.ceil(pag.total / pag.limit) || 1);
        if (newPage >= 1 && newPage <= maxPage) {
            pag.page = newPage;
        }
    }

    _syncShopRoutesPagination() {
        const total = this.filteredShopRouteLines.length;
        const pag = this.state.pagination.shopRoutes;
        pag.total = total;
        const maxPage = Math.max(1, Math.ceil(total / pag.limit) || 1);
        if (pag.page > maxPage) {
            pag.page = maxPage;
        }
        if (pag.page < 1) {
            pag.page = 1;
        }
    }

    openAddRouteModal() {
        if (!this.state.selectedShopDetails) {
            return;
        }
        this.state.showAddRouteModal = true;
        this.state.addRouteSearchQuery = '';
        this.state.addRouteSelectedIds = {};
        this.state.pagination.addRoutes.page = 1;
        this.fetchAddRouteCandidates();
    }

    closeAddRouteModal() {
        this.state.showAddRouteModal = false;
        this.state.addRouteSearchQuery = '';
        this.state.tableAddRouteCandidates = [];
        this.state.addRouteSelectedIds = {};
        this.state.isLoadingAddRoutes = false;
        this.state.isAddingRoutes = false;
        this.state.pagination.addRoutes.page = 1;
        this.state.pagination.addRoutes.total = 0;
    }

    onAddRouteSearchInput() {
        this.state.pagination.addRoutes.page = 1;
        this.debouncedFetchAddRouteCandidates();
    }

    changeAddRoutePage(direction) {
        const pag = this.state.pagination.addRoutes;
        const newPage = pag.page + direction;
        const maxPage = Math.max(1, Math.ceil(pag.total / pag.limit));
        if (newPage >= 1 && newPage <= maxPage) {
            pag.page = newPage;
            this.fetchAddRouteCandidates();
        }
    }

    async fetchAddRouteCandidates() {
        if (!this.state.selectedShopDetails || !this.state.showAddRouteModal) {
            return;
        }
        this.state.isLoadingAddRoutes = true;
        try {
            const pag = this.state.pagination.addRoutes;
            const assigned = this.state.selectedShopDetails.route_ids || [];
            let domain = shahtajCompanyDomain([['active', '=', true]]);
            if (assigned.length) {
                domain.push(['id', 'not in', assigned]);
            }
            if (this.state.addRouteSearchQuery) {
                domain.push(
                    '|',
                    ['name', 'ilike', this.state.addRouteSearchQuery],
                    ['zone_id.name', 'ilike', this.state.addRouteSearchQuery],
                );
            }
            const [total, records] = await Promise.all([
                this.orm.searchCount('shahtaj.route', domain),
                this.orm.searchRead(
                    'shahtaj.route',
                    domain,
                    ['id', 'name', 'zone_id'],
                    { limit: pag.limit, offset: (pag.page - 1) * pag.limit, order: 'name asc' },
                ),
            ]);
            this.state.pagination.addRoutes.total = total;
            this.state.tableAddRouteCandidates = records;
        } catch (error) {
            this.notification.add(
                "Failed to load routes: " + (error.data?.message || error.message),
                { type: "danger" },
            );
        } finally {
            this.state.isLoadingAddRoutes = false;
        }
    }

    toggleAddRouteSelection(routeId) {
        const next = { ...this.state.addRouteSelectedIds };
        if (next[routeId]) {
            delete next[routeId];
        } else {
            next[routeId] = true;
        }
        this.state.addRouteSelectedIds = next;
    }

    toggleSelectAllAddRoutePage(ev) {
        const selectAll = ev.target.checked;
        const next = { ...this.state.addRouteSelectedIds };
        for (const route of this.state.tableAddRouteCandidates) {
            if (selectAll) {
                next[route.id] = true;
            } else {
                delete next[route.id];
            }
        }
        this.state.addRouteSelectedIds = next;
    }

    async refreshShopRouteMembership() {
        const shop = this.state.selectedShopDetails;
        if (!shop) {
            return;
        }
        const [updated] = await this.orm.read(
            'res.partner',
            [shop.id],
            ['route_ids', 'shahtaj_routes_display', 'shahtaj_route_tag'],
        );
        if (!updated) {
            return;
        }
        shop.route_ids = updated.route_ids;
        shop.shahtaj_routes_display = updated.shahtaj_routes_display;
        shop.shahtaj_route_tag = updated.shahtaj_route_tag;
        shop.route_lines = await this._loadShopRouteLines(shop.route_ids || []);
        this._syncShopRoutesPagination();
        await this.fetchDashboardData();
        await this.fetchActiveList();
    }

    async confirmAddSelectedRoutes() {
        if (this.state.isAddingRoutes) {
            return;
        }
        const shop = this.state.selectedShopDetails;
        const routeIds = Object.keys(this.state.addRouteSelectedIds)
            .filter((id) => this.state.addRouteSelectedIds[id])
            .map((id) => parseInt(id, 10));
        if (!shop || !routeIds.length) {
            this.notification.add("Select at least one route to add.", { type: "warning" });
            return;
        }
        this.state.isAddingRoutes = true;
        try {
            await this.orm.write('res.partner', [shop.id], {
                route_ids: routeIds.map((routeId) => [4, routeId]),
            });
            this.notification.add(
                `${routeIds.length} route(s) assigned to this shop.`,
                { type: "success" },
            );
            this.closeAddRouteModal();
            await this.refreshShopRouteMembership();
        } catch (error) {
            this.notification.add(
                "Failed to add routes: " + (error.data?.message || error.message),
                { type: "danger" },
            );
        } finally {
            this.state.isAddingRoutes = false;
        }
    }

    removeRouteFromShop(line) {
        const shop = this.state.selectedShopDetails;
        if (!shop || !line) {
            return;
        }
        this.state.confirmModal = {
            isOpen: true,
            title: 'Remove shop from route',
            message: `Remove this shop from "${line.route_name}"? The shop stays on any other routes.`,
            onConfirm: async () => {
                try {
                    await this.orm.write('res.partner', [shop.id], {
                        route_ids: [[3, line.route_id]],
                    });
                    this.notification.add("Shop removed from this route.", { type: "success" });
                    await this.refreshShopRouteMembership();
                } catch (error) {
                    this.notification.add(
                        "Failed to remove route: " + (error.data?.message || error.message),
                        { type: "danger" },
                    );
                } finally {
                    this.closeConfirm();
                }
            },
        };
    }

    async editShopFromDetails() {
        const shop = this.state.selectedShopDetails;
        if (!shop) {
            return;
        }
        const shopId = shop.id;
        this.closeAddRouteModal();
        this.state.returnToShopDetailsAfterEdit = shopId;
        this.closeShopDetails();
        await this.editShop({ id: shopId });
    }

    // Checklist specific pagination handlers
    onChecklistSearchInput() {
        this.state.pagination.routeChecklist.page = 1;
        this.debouncedFetchRouteChecklist();
    }
    changeChecklistPage(direction) {
        const pag = this.state.pagination.routeChecklist;
        const newPage = pag.page + direction;
        const maxPage = Math.max(1, Math.ceil(pag.total / pag.limit));
        if (newPage >= 1 && newPage <= maxPage) {
            pag.page = newPage;
            this.fetchRouteChecklist();
        }
    }
    cancelForms() {
        const reopenShopId = this.state.returnToShopDetailsAfterEdit;
        this.state.returnToShopDetailsAfterEdit = null;

        this.state.showAreaForm = false;
        this.state.showRouteForm = false;
        this.state.showShopForm = false;
        
        this.state.editingAreaId = null;
        this.state.editingRouteId = null;
        this.state.editingShopId = null;
        this.closeShopActionMenu();

        this.resetForms();

        if (reopenShopId) {
            this.viewShopDetails(reopenShopId);
        }
    }

    resetForms() {
        this.state.areaForm = { name: '', is_active: true };
        this.state.routeForm = { name: '', zone_id: '', is_active: true };
        this.state.shopForm = { 
            name: '', owner_name: '', owner_phone: '', owner_cnic_number: '', address: '',
            shopCategory: 'cash',
            creditLimit: '', legacyBalance: '', outstandingBalance: '',
            owner_cnic_front: null, owner_cnic_back: null, 
            owner_photo: null, shop_exterior_photo: null,
            preview_owner_cnic_front: null, preview_owner_cnic_back: null, 
            preview_owner_photo: null, preview_shop_exterior_photo: null
        };
    }
    // --- Archive Logic & Getters ---
    async toggleArchive(model, id, makeActive) {
        if (this.state.isTogglingArchive) {
            return;
        }
        this.state.isTogglingArchive = true;
        try {
            if (makeActive) {
                if (model === 'shahtaj.route') {
                    const impact = await this.orm.call('shahtaj.route', 'get_restore_impact', [[id]]);
                    const message = this.buildRestoreMessage(model, impact);
                    this.showConfirm("Restore Route", message, () => this.executeToggleArchive(model, id, makeActive));
                    return;
                }
                await this.executeToggleArchive(model, id, makeActive);
                return;
            }
            const impact = await this.getArchiveImpact(model, id);
            const message = this.buildArchiveMessage(model, impact);
            this.showConfirm("Archive Territory Item", message, () => this.executeToggleArchive(model, id, makeActive));
        } catch (error) {
            this.notification.add(
                (makeActive ? "Could not load restore impact: " : "Could not load archive impact: ")
                    + (error.data?.message || error.message),
                { type: "danger" },
            );
        } finally {
            this.state.isTogglingArchive = false;
        }
    }

    async getArchiveImpact(model, id) {
        if (model === 'shahtaj.zone') {
            return this.orm.call('shahtaj.zone', 'get_archive_impact', [[id]]);
        }
        if (model === 'shahtaj.route') {
            return this.orm.call('shahtaj.route', 'get_archive_impact', [[id]]);
        }
        if (model === 'res.partner') {
            return this.orm.call('res.partner', 'get_archive_impact', [[id]]);
        }
        return {};
    }

    buildRestoreMessage(model, impact) {
        if (model === 'shahtaj.route') {
            return `Restoring this route will reactivate ${impact.inactive_schedule_count || 0} weekly schedule(s) and regenerate visit tasks for bookers on this route. Shops are not cascade-archived with the route. Continue?`;
        }
        return "Restore this item?";
    }

    buildArchiveMessage(model, impact) {
        if (model === 'shahtaj.zone') {
            return `This will archive the zone and ${impact.active_route_count || 0} active route(s), and deactivate ${impact.active_schedule_count || 0} weekly schedule(s). Shops stay active; pending visit tasks on those routes will be cancelled. Continue?`;
        }
        if (model === 'shahtaj.route') {
            return `This will archive the route and deactivate ${impact.active_schedule_count || 0} weekly schedule(s). ${impact.active_shop_count || 0} linked shop(s) stay active and keep any other routes; pending tasks on this route will be cancelled. Continue?`;
        }
        if (model === 'res.partner') {
            return `This will archive the shop and cancel ${impact.pending_task_count || 0} pending visit task(s). Continue?`;
        }
        return "Are you sure you want to move this item to the archive?";
    }

 async executeToggleArchive(model, id, makeActive) {
        if (this._archiveExecuting) {
            return;
        }
        this._archiveExecuting = true;
        this.state.isTogglingArchive = true;
        try {
            await this.orm.write(model, [id], { active: makeActive });
            await this.fetchDashboardData();
            await this.fetchActiveList(); 
            if (this.state.selectedShopDetails && this.state.selectedShopDetails.id === id) {
                this.closeShopDetails();
            }
            this.notification.add(`Item successfully ${makeActive ? 'restored' : 'archived'}.`, { type: "success" });
        } catch (error) {
            this.notification.add("Failed to update archive status: " + (error.data?.message || error.message), { type: "danger" });
        } finally {
            this._archiveExecuting = false;
            this.state.isTogglingArchive = false;
        }
    }

    get archivedZones() { return this.state.areas.filter(a => !a.active); }
    get archivedRoutes() { return this.state.routes.filter(r => !r.active); }
    get archivedShops() { return this.state.shops.filter(s => !s.active); }

    onZoneChange() {
        this.state.shopForm.route_id = '';
    }

    get filteredRoutes() {
        if (!this.state.shopForm.zone_id) return [];
        const selectedZoneId = parseInt(this.state.shopForm.zone_id);
        const zone = this.state.areas.find((area) => area.id === selectedZoneId);
        if (!zone || !zone.active) return [];
        return this.state.routes.filter(
            (route) => route.active
                && route.zone_id
                && route.zone_id[0] === selectedZoneId,
        );
    }

    onFileChange(ev, fieldName) {
        const file = ev.target.files[0];
        if (!file) return;

        const reader = new FileReader();
        reader.onload = (e) => {
            const dataUrl = e.target.result;
            const base64Data = dataUrl.split(',')[1];
            
            this.state.shopForm[fieldName] = base64Data;
            this.state.shopForm[`preview_${fieldName}`] = dataUrl;
        };
        reader.readAsDataURL(file);
    }

    toggleShopActionMenu(shopId, ev) {
        if (ev) {
            ev.preventDefault();
            ev.stopPropagation();
        }
        this.state.shopActionMenuId = this.state.shopActionMenuId === shopId ? null : shopId;
    }

    closeShopActionMenu() {
        this.state.shopActionMenuId = null;
    }

    onShopMenuEdit(shop) {
        this.closeShopActionMenu();
        this.editShop(shop);
    }

    onShopMenuArchive(shop) {
        this.closeShopActionMenu();
        this.toggleArchive('res.partner', shop.id, false);
    }

    onShopMenuDisapprove(shop) {
        this.closeShopActionMenu();
        if (!shop || !shop.id) {
            return;
        }
        this.confirmRejectShop(shop.id, shop.name, shop.shop_approval_state);
    }

    formatShopRoutes(shop) {
        if (!shop) {
            return 'Unassigned';
        }
        if (shop.shahtaj_routes_display) {
            return shop.shahtaj_routes_display;
        }
        if (shop.shahtaj_route_tag === 'unassigned') {
            return 'Unassigned';
        }
        return 'Unassigned';
    }

    async _loadShopRouteLines(routeIds) {
        if (!routeIds || !routeIds.length) {
            return [];
        }
        const routes = await this.orm.read(
            'shahtaj.route',
            routeIds,
            ['id', 'name', 'zone_id'],
        );
        return routes
            .slice()
            .sort((a, b) => {
                const az = (a.zone_id && a.zone_id[1]) || '';
                const bz = (b.zone_id && b.zone_id[1]) || '';
                if (az !== bz) {
                    return az.localeCompare(bz);
                }
                return (a.name || '').localeCompare(b.name || '');
            })
            .map((route) => ({
                route_id: route.id,
                route_name: route.name || '—',
                zone_name: (route.zone_id && route.zone_id[1]) || '—',
            }));
    }

    get shopDetailImages() {
        const shop = this.state.selectedShopDetails;
        const fields = [
            { key: "owner_cnic_front", title: "CNIC Front", filename: "cnic-front" },
            { key: "owner_cnic_back", title: "CNIC Back", filename: "cnic-back" },
            { key: "owner_photo", title: "Owner Photo", filename: "owner-photo" },
            { key: "shop_exterior_photo", title: "Shop Exterior / PFA License Number", filename: "shop-exterior" },
        ];
        return fields.map((field) => ({
            ...field,
            meta: shop ? this.shopImageMeta(shop[field.key]) : null,
        }));
    }

    get activeShopImagePreview() {
        if (!this.state.shopImagePreview.open) {
            return null;
        }
        return this.shopDetailImages.find((image) => image.key === this.state.shopImagePreview.key && image.meta) || null;
    }

    shopImageMeta(value) {
        const raw = this._cleanImageB64(value);
        if (!raw) {
            return null;
        }
        const kind = this._sniffImageKind(raw);
        return {
            raw,
            src: `data:${kind.mime};base64,${raw}`,
            ext: kind.ext,
            mime: kind.mime,
            sizeLabel: this._formatImageSize(this._base64ByteLength(raw)),
        };
    }

    _cleanImageB64(value) {
        if (!value || typeof value !== "string") {
            return "";
        }
        let raw = value.trim();
        const marker = "base64,";
        const markerAt = raw.indexOf(marker);
        if (raw.startsWith("data:") && markerAt !== -1) {
            raw = raw.slice(markerAt + marker.length);
        }
        return raw.replace(/\s/g, "");
    }

    _base64ByteLength(raw) {
        const padding = raw.endsWith("==") ? 2 : raw.endsWith("=") ? 1 : 0;
        return Math.max(0, Math.floor((raw.length * 3) / 4) - padding);
    }

    _formatImageSize(bytes) {
        if (bytes < 1024) {
            return `${bytes} B`;
        }
        const kb = bytes / 1024;
        if (kb < 1024) {
            return kb < 10 ? `${kb.toFixed(1)} KB` : `${Math.round(kb)} KB`;
        }
        const mb = bytes / (1024 * 1024);
        return mb < 10 ? `${mb.toFixed(1)} MB` : `${Math.round(mb)} MB`;
    }

    _sniffImageKind(raw) {
        const fallback = { ext: "JPG", mime: "image/jpeg" };
        const sample = raw.slice(0, 24);
        const padded = sample + "=".repeat((4 - (sample.length % 4)) % 4);
        let binary = "";
        try {
            binary = atob(padded);
        } catch (_error) {
            return fallback;
        }
        const bytes = [];
        for (let i = 0; i < Math.min(binary.length, 16); i++) {
            bytes.push(binary.charCodeAt(i));
        }
        if (bytes[0] === 0xff && bytes[1] === 0xd8) {
            return fallback;
        }
        if (bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47) {
            return { ext: "PNG", mime: "image/png" };
        }
        if (bytes[0] === 0x47 && bytes[1] === 0x49 && bytes[2] === 0x46) {
            return { ext: "GIF", mime: "image/gif" };
        }
        if (bytes[0] === 0x42 && bytes[1] === 0x4d) {
            return { ext: "BMP", mime: "image/bmp" };
        }
        if (
            bytes[0] === 0x52 && bytes[1] === 0x49 && bytes[2] === 0x46 && bytes[3] === 0x46
            && bytes[8] === 0x57 && bytes[9] === 0x45 && bytes[10] === 0x42 && bytes[11] === 0x50
        ) {
            return { ext: "WEBP", mime: "image/webp" };
        }
        return fallback;
    }

    openShopImagePreview(image) {
        if (!image?.meta) {
            return;
        }
        this.state.shopImagePreview = { open: true, key: image.key };
    }

    closeShopImagePreview() {
        this.state.shopImagePreview = { open: false, key: "" };
    }

    downloadShopImage(image) {
        const meta = image?.meta;
        if (!meta) {
            return;
        }
        let binary = "";
        try {
            binary = atob(meta.raw);
        } catch (_error) {
            this.notification.add("This image could not be downloaded.", { type: "warning" });
            return;
        }
        const bytes = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i++) {
            bytes[i] = binary.charCodeAt(i);
        }
        const shopName = (this.state.selectedShopDetails?.name || "shop")
            .replace(/[^\w\-]+/g, "-")
            .replace(/-+/g, "-")
            .replace(/^-|-$/g, "")
            .slice(0, 40) || "shop";
        const url = URL.createObjectURL(new Blob([bytes], { type: meta.mime }));
        const link = document.createElement("a");
        link.href = url;
        link.download = `${shopName}-${image.filename}.${meta.ext.toLowerCase()}`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
    }

    async _openRequestedShopDetails(props = this.props) {
        const shopId = props.requestedOpenShopId ? parseInt(props.requestedOpenShopId, 10) : 0;
        if (!shopId || this.state.activeSubTab !== "shops") {
            return;
        }
        try {
            await this.viewShopDetails(shopId);
        } catch (error) {
            this.notification.add(
                "Failed to open shop details: " + (error.data?.message || error.message),
                { type: "danger" },
            );
        }
    }

    async viewShopDetails(shopId, { soft = false } = {}) {
        this.closeShopActionMenu();
        this.state.isRefreshingShopDetails = true;
        try {
            const shop = await this.orm.call(
                "res.partner",
                "shahtaj_get_shop_detail_snapshot",
                [shopId],
                { include_images: !soft },
            );
            if (!shop) {
                this.notification.add(`Shop ID ${shopId} was not found.`, { type: "warning" });
                return;
            }
            shop.route_lines = await this._loadShopRouteLines(shop.route_ids || []);
            if (soft && this.state.selectedShopDetails?.id === shopId) {
                // Keep already-loaded images; refresh status/financials/GPS.
                const prev = this.state.selectedShopDetails;
                this.state.selectedShopDetails = {
                    ...prev,
                    ...shop,
                    owner_cnic_front: shop.owner_cnic_front ?? prev.owner_cnic_front,
                    owner_cnic_back: shop.owner_cnic_back ?? prev.owner_cnic_back,
                    owner_photo: shop.owner_photo ?? prev.owner_photo,
                    shop_exterior_photo: shop.shop_exterior_photo ?? prev.shop_exterior_photo,
                    route_lines: shop.route_lines,
                };
            } else {
                this.state.selectedShopDetails = shop;
                this.state.shopRouteSearchQuery = '';
                this.state.pagination.shopRoutes.page = 1;
            }
            this.state.shopCategoryEdit = shop.shahtaj_shop_category || 'credit';
            this._syncShopRoutesPagination();
        } catch (error) {
            this.notification.add(
                "Failed to load shop details: " + (error.data?.message || error.message),
                { type: "danger" },
            );
        } finally {
            this.state.isRefreshingShopDetails = false;
        }
    }

    async refreshShopDetails({ soft = false, silent = false } = {}) {
        if (!this.state.selectedShopDetails?.id || this.state.isRefreshingShopDetails) {
            return;
        }
        const shopId = this.state.selectedShopDetails.id;
        await this.viewShopDetails(shopId, { soft });
        if (!silent) {
            this.notification.add("Shop details refreshed.", { type: "success" });
        }
    }

    closeShopDetails() {
        this.closeAddRouteModal();
        this.closeShopImagePreview();
        this.state.selectedShopDetails = null;
        this.state.shopCategoryEdit = 'credit';
        this.state.shopRouteSearchQuery = '';
        this.state.pagination.shopRoutes.page = 1;
        this.state.pagination.shopRoutes.total = 0;
        this.closeShopActionMenu();
    }

    async saveShopCategory() {
        if (!this.state.selectedShopDetails || this.state.isSavingShopCategory) return;
        const shopId = this.state.selectedShopDetails.id;
        this.state.isSavingShopCategory = true;
        try {
            await this.orm.write("res.partner", [shopId], { shahtaj_shop_category: this.state.shopCategoryEdit });
            await this.viewShopDetails(shopId);
            await this.fetchDashboardData();
            this.notification.add("Shop category updated.", { type: "success" });
        } catch (error) {
            this.notification.add("Failed to update shop category: " + (error.data?.message || error.message), { type: "danger" });
        } finally {
            this.state.isSavingShopCategory = false;
        }
    }

   async approveShop(shopId, invoiceDecision = null) {
        if (this.state.isApprovingShop) {
            return;
        }
        this.state.isApprovingShop = true;
        try {
            const context = { shahtaj_legacy_invoice_silent: true };
            if (invoiceDecision === 'yes' || invoiceDecision === 'no') {
                context.shahtaj_legacy_invoice_decision = invoiceDecision;
            }
            await this.orm.call(
                "res.partner",
                "action_approve_shop",
                [[shopId]],
                { context },
            );
            await this.fetchDashboardData();
            if (this.state.selectedShopDetails && this.state.selectedShopDetails.id === shopId) {
                await this.viewShopDetails(shopId);
            }
            await this.fetchActiveList();
            this.notification.add(
                invoiceDecision === 'yes'
                    ? "Shop approved and legacy invoice created."
                    : "Shop approved successfully.",
                { type: "success" },
            );
        } catch (error) {
            this.notification.add("Failed to approve shop: " + (error.data?.message || error.message), { type: "danger" });
        } finally {
            this.state.isApprovingShop = false;
        }
    }

    async confirmApproveShop(shopId) {
        if (this.state.isApprovingShop) {
            return;
        }
        this.state.isApprovingShop = true;
        try {
            const prompt = await this.orm.call(
                "res.partner",
                "shahtaj_shop_needs_legacy_invoice_prompt",
                [[shopId]],
            );
            if (prompt?.needed) {
                const amount = Number(prompt.amount || 0);
                const amountLabel = Number.isFinite(amount)
                    ? amount.toLocaleString(undefined, { maximumFractionDigits: 2 })
                    : String(prompt.amount || '');
                this.showConfirm(
                    "Create Legacy Invoice?",
                    `This shop has a legacy balance of Rs. ${amountLabel}.\n\nYes: approve and create the opening invoice now.\nNo: approve only (invoice later from Settings).`,
                    () => this.approveShop(shopId, 'yes'),
                    {
                        confirmLabel: 'Yes — Create Invoice',
                        confirmClass: 'btn btn-primary ms-2 fw-bold px-4',
                        secondaryLabel: 'No — Approve Only',
                        onSecondary: () => this.approveShop(shopId, 'no'),
                        cancelLabel: 'Cancel',
                    },
                );
                return;
            }
        } catch (error) {
            // Fall through to approve without prompt if helper fails.
            this.notification.add(
                "Could not check legacy invoice prompt: " + (error.data?.message || error.message),
                { type: "warning" },
            );
        } finally {
            this.state.isApprovingShop = false;
        }
        await this.approveShop(shopId, 'no');
    }

    async rejectShop(shopId) {
        if (this.state.isRejectingShop) {
            return;
        }
        this.state.isRejectingShop = true;
        try {
            await this.orm.call("res.partner", "action_reject_shop", [[shopId]]);
            await this.fetchDashboardData();
            if (this.state.selectedShopDetails && this.state.selectedShopDetails.id === shopId) {
                await this.viewShopDetails(shopId);
            }
            await this.fetchActiveList();
            this.notification.add("Shop disapproved / rejected.", { type: "info" });
        } catch (error) {
            this.notification.add("Failed to disapprove shop: " + (error.data?.message || error.message), { type: "danger" });
        } finally {
            this.state.isRejectingShop = false;
        }
    }

    confirmRejectShop(shopId, shopName = '', approvalState = '') {
        const label = shopName ? `“${shopName}”` : 'this shop';
        const isApproved = approvalState === 'approved';
        const title = isApproved ? 'Disapprove Shop?' : 'Reject Shop Application?';
        const message = isApproved
            ? `Disapprove ${label}?\n\nThis changes approval status to Rejected.\nPending visit tasks for this shop will be cancelled.\n\nThis does NOT clear GPS or on-site verification.\n\nContinue?`
            : `Reject registration for ${label}?\n\nThe shop will be marked Rejected and will not be used for schedules/visits until approved again.\nThe order booker can update and resubmit if needed.\n\nThis does NOT clear GPS verification.\n\nContinue?`;
        this.showConfirm(
            title,
            message,
            () => this.rejectShop(shopId),
            {
                confirmLabel: isApproved ? 'Yes — Disapprove' : 'Yes — Reject',
                cancelLabel: 'Cancel',
                confirmClass: 'btn btn-danger ms-2 fw-bold px-4',
            },
        );
    }

    approveSelectedShop() {
        if (!this.state.selectedShopDetails) return;
        this.confirmApproveShop(this.state.selectedShopDetails.id);
    }

    rejectSelectedShop() {
        if (!this.state.selectedShopDetails) return;
        this.confirmRejectShop(
            this.state.selectedShopDetails.id,
            this.state.selectedShopDetails.name,
            this.state.selectedShopDetails.shop_approval_state,
        );
    }

    confirmResetShopVerification(shopId, shopName = '') {
        const label = shopName ? `“${shopName}”` : 'this shop';
        this.showConfirm(
            'Reset Verification & GPS?',
            `Reset on-site verification for ${label}?\n\nThis will:\n• Mark the shop as Not Verified\n• Clear GPS latitude/longitude\n• Require the order booker to re-verify and take an exterior photo on the next visit\n\nThis does NOT change approval (Approved/Pending/Rejected stays the same).\n\nContinue?`,
            () => this.resetShopFieldVerification(shopId),
            {
                confirmLabel: 'Yes — Reset GPS',
                cancelLabel: 'Cancel',
                confirmClass: 'btn btn-warning ms-2 fw-bold px-4 text-dark',
            },
        );
    }

    async resetShopFieldVerification(shopId) {
        if (this.state.isResettingShopVerification) {
            return;
        }
        this.state.isResettingShopVerification = true;
        this.closeShopActionMenu();
        try {
            await this.orm.call(
                'res.partner',
                'action_shahtaj_reset_field_verification',
                [[shopId]],
            );
            await this.fetchDashboardData();
            if (this.state.selectedShopDetails && this.state.selectedShopDetails.id === shopId) {
                await this.viewShopDetails(shopId);
            }
            await this.fetchActiveList();
            this.notification.add(
                'Shop unmarked as verified. GPS cleared — booker must re-verify on site.',
                { type: 'warning' },
            );
        } catch (error) {
            this.notification.add(
                'Failed to reset verification: ' + (error.data?.message || error.message),
                { type: 'danger' },
            );
        } finally {
            this.state.isResettingShopVerification = false;
        }
    }

    confirmResetSelectedShopVerification() {
        if (!this.state.selectedShopDetails) return;
        this.confirmResetShopVerification(
            this.state.selectedShopDetails.id,
            this.state.selectedShopDetails.name,
        );
    }

    onShopMenuResetVerification(shop) {
        this.closeShopActionMenu();
        if (!shop || !shop.id) return;
        this.confirmResetShopVerification(shop.id, shop.name);
    }

    editArea(area) {
        this.state.areaForm = { name: area.name, is_active: area.active };
        this.state.editingAreaId = area.id;
        this.state.showAreaForm = true;
    }

    editRoute(route) {
        this.state.routeForm = { 
            name: route.name, 
            zone_id: route.zone_id ? route.zone_id[0] : '', 
            is_active: route.active 
        };
        this.state.editingRouteId = route.id;
        this.state.showRouteForm = true;
    }

    async editShop(shop) {
        const details = await this.orm.read("res.partner", [shop.id], [
            "name", "owner_name", "phone", "owner_cnic_number", "shop_license_number",
            "shahtaj_shop_category", "credit_limit", "legacy_balance"
        ]);

        if (details.length > 0) {
            const d = details[0];
            this.state.shopForm = {
                name: d.name || '',
                owner_name: d.owner_name || '',
                owner_phone: d.phone || '',
                owner_cnic_number: d.owner_cnic_number || '',
                shop_license_number: d.shop_license_number || '',
                shopCategory: d.shahtaj_shop_category || 'credit',
                creditLimit: d.credit_limit || '',
                legacyBalance: d.legacy_balance || '',
                owner_cnic_front: null, owner_cnic_back: null, 
                owner_photo: null, shop_exterior_photo: null,
                preview_owner_cnic_front: null, preview_owner_cnic_back: null, 
                preview_owner_photo: null, preview_shop_exterior_photo: null
            };
            this.state.editingShopId = shop.id;
            this.state.showShopForm = true;
        }
    }

    async saveArea() {
        if (this.state.isSavingArea) {
            return;
        }
        if (!this.state.areaForm.name) return;

        const payload = {
            name: this.state.areaForm.name,
            active: this.state.areaForm.is_active
        };

        this.state.isSavingArea = true;
        try {
            if (this.state.editingAreaId) {
                await this.orm.write("shahtaj.zone", [this.state.editingAreaId], payload);
            } else {
                await this.orm.create("shahtaj.zone", [payload]);
            }

            this.cancelForms();
            await this.fetchDashboardData();
            await this.fetchActiveList(); // FIX: Refresh table immediately
        } catch (error) {
            this.notification.add("Failed to save zone: " + (error.data?.message || error.message), { type: "danger" });
        } finally {
            this.state.isSavingArea = false;
        }
    }

   async saveRoute() {
        if (this.state.isSavingRoute) {
            return;
        }
        if (!this.state.routeForm.name || !this.state.routeForm.zone_id) {
            this.notification.add("Route Name and Parent Zone are required.", { type: "warning" });
            return;
        }
        const zoneId = parseInt(this.state.routeForm.zone_id, 10);
        const zone = this.state.areas.find((a) => a.id === zoneId);
        if (!zone || !zone.active) {
            this.notification.add(
                "Select an active zone. Archived zones cannot be used for routes.",
                { type: "warning" },
            );
            return;
        }

        const payload = {
            name: this.state.routeForm.name,
            zone_id: zoneId,
            active: this.state.routeForm.is_active
        };

        this.state.isSavingRoute = true;
        try {
            if (this.state.editingRouteId) {
                await this.orm.write("shahtaj.route", [this.state.editingRouteId], payload);
            } else {
                await this.orm.create("shahtaj.route", [payload]);
            }
            this.cancelForms();
            await this.fetchDashboardData();
            await this.fetchActiveList(); // FIX: Refresh table immediately
        } catch (error) {
            this.notification.add("Failed to save route: " + (error.data?.message || error.message), { type: "danger" });
        } finally {
            this.state.isSavingRoute = false;
        }
    }

    async saveShop() {
        if (this.state.isLoading) {
            return;
        }
        const phone = this.state.shopForm.owner_phone;
        const cnic = this.state.shopForm.owner_cnic_number;

        if (!(this.state.shopForm.name || '').trim()) {
            this.notification.add("Shop name is required.", { type: "warning" });
            return;
        }
        const isCreditShop = (this.state.shopForm.shopCategory || 'cash') === 'credit';
        const creditLimit = parseFloat(this.state.shopForm.creditLimit);
        if (isCreditShop && !(creditLimit > 0)) {
            this.notification.add("Credit limit must be greater than 0 for a credit shop.", { type: "warning" });
            return;
        }

        this.state.isLoading = true;
        
        try {
            const payload = {
                is_shahtaj_shop: true,
                company_type: 'company',
                shahtaj_shop_category: this.state.shopForm.shopCategory || 'cash',
                name: this.state.shopForm.name,
                owner_name: this.state.shopForm.owner_name || false,
                owner_phone: phone || false,
                phone: phone || false,
                owner_cnic_number: cnic || false,
                shop_license_number: this.state.shopForm.shop_license_number || false,
                credit_limit: isCreditShop ? creditLimit : 0.0,
                legacy_balance: parseFloat(this.state.shopForm.legacyBalance) || 0.0,
            };

            if (this.state.shopForm.owner_cnic_front) payload.owner_cnic_front = this.state.shopForm.owner_cnic_front;
            if (this.state.shopForm.owner_cnic_back) payload.owner_cnic_back = this.state.shopForm.owner_cnic_back;
            if (this.state.shopForm.owner_photo) payload.owner_photo = this.state.shopForm.owner_photo;

            const reopenShopId = this.state.returnToShopDetailsAfterEdit
                || (this.state.editingShopId || null);
            const cameFromDetails = !!this.state.returnToShopDetailsAfterEdit;

            if (this.state.editingShopId) {
                await this.orm.write("res.partner", [this.state.editingShopId], payload);
                this.notification.add("Shop updated successfully.", { type: "success" });
            } else {
                payload.shop_approval_state = 'pending';
                await this.orm.create("res.partner", [payload]);
                this.notification.add("Shop registered and pending approval.", { type: "success" });
            }

            // Avoid cancelForms auto-reopening before lists refresh; reopen after.
            this.state.returnToShopDetailsAfterEdit = null;
            this.cancelForms();
            await this.fetchDashboardData();
            await this.fetchActiveList();
            if (cameFromDetails && reopenShopId) {
                await this.viewShopDetails(reopenShopId);
            }
        } catch (error) {
            this.notification.add("Failed to save shop: " + (error.data?.message || error.message), { type: "danger" });
        } finally {
            this.state.isLoading = false;
        }
    }
}

