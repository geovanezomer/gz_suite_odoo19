/** Copyright (C) NexGen Solutions */
/** @odoo-module **/

import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { useService } from "@web/core/utils/hooks";
import { Component, useState } from "@odoo/owl";
import { useRecordObserver } from "@web/model/relational_model/utils";

export class AmSearchItemsSelector extends Component {
    static template = "access_management_ai.AmSearchItemsSelector";
    static props = {
        ...standardFieldProps,
        itemType: { type: String, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            availableItems: [],
            loading: false,
        });
        this.lastModelId = null;

        useRecordObserver(async (record) => {
            await this.loadItems(record);
        });
    }

    get selectedKeys() {
        const val = this.props.record.data[this.props.name];
        return val ? val.split(",").map((k) => k.trim()).filter((k) => k) : [];
    }

    get itemType() {
        return this.props.itemType || "filter";
    }

    _getModelId(val) {
        if (!val) {
            return false;
        }
        if (Array.isArray(val)) {
            return val[0];
        }
        if (typeof val === "object" && val.id !== undefined) {
            return val.id;
        }
        if (typeof val === "object" && val.resId !== undefined) {
            return val.resId;
        }
        return val;
    }

    async loadItems(record) {
        const modelId = this._getModelId(record.data.model_id);
        if (this.lastModelId === modelId && this.state.availableItems.length) {
            return;
        }
        this.lastModelId = modelId;
        if (!modelId) {
            this.state.availableItems = [];
            return;
        }
        this.state.loading = true;
        try {
            const items = await this.orm.call(
                "access.management.model",
                "get_search_menu_items",
                [modelId, this.itemType]
            );
            this.state.availableItems = items || [];
        } catch (_e) {
            this.state.availableItems = [];
        } finally {
            this.state.loading = false;
        }
    }

    toggleKey(key) {
        if (this.props.readonly) {
            return;
        }
        let current = [...this.selectedKeys];
        if (current.includes(key)) {
            current = current.filter((k) => k !== key);
        } else {
            current.push(key);
        }
        const newVal = current.length ? current.join(",") : false;
        this.props.record.update({ [this.props.name]: newVal });
    }
}

registry.category("fields").add("am_search_items_selector", {
    component: AmSearchItemsSelector,
    extractProps: ({ options }) => ({
        itemType: options.item_type || "filter",
    }),
});
