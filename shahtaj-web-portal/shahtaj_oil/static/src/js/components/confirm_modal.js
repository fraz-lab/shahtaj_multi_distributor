/** @odoo-module **/
import { Component, useState } from "@odoo/owl";

export class ConfirmModal extends Component {
    static template = "shahtaj_oil.ConfirmModal";
    static props = {
        title: { type: String, optional: true },
        message: { type: String },
        onConfirm: { type: Function },
        onCancel: { type: Function },
        confirmLabel: { type: String, optional: true },
        cancelLabel: { type: String, optional: true },
        confirmClass: { type: String, optional: true },
        secondaryLabel: { type: String, optional: true },
        onSecondary: {
            type: [Function, { value: null }, { value: false }, { value: undefined }],
            optional: true,
        },
    };

    setup() {
        this.state = useState({ confirming: false, secondaryBusy: false });
    }

    get busy() {
        return this.state.confirming || this.state.secondaryBusy;
    }

    _clearFlag(flag) {
        try {
            this.state[flag] = false;
        } catch (_error) {
            // Parent may unmount the modal after the action finishes.
        }
    }

    onCancelClick() {
        if (this.busy) {
            return;
        }
        this.props.onCancel();
    }

    async onConfirmClick() {
        if (this.busy) {
            return;
        }
        this.state.confirming = true;
        try {
            await this.props.onConfirm();
        } finally {
            this._clearFlag("confirming");
        }
    }

    async onSecondaryClick() {
        if (!this.props.onSecondary || this.busy) {
            return;
        }
        this.state.secondaryBusy = true;
        try {
            await this.props.onSecondary();
        } finally {
            this._clearFlag("secondaryBusy");
        }
    }
}
