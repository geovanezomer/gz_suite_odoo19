/** Copyright (C) NexGen Solutions */
/** @odoo-module **/

import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { useService } from "@web/core/utils/hooks";
import { Component, useState } from "@odoo/owl";
import { useRecordObserver } from "@web/model/relational_model/utils";

export class DynamicElementSelection extends Component {
    static template = "access_management_ai.DynamicElementSelection";
    static props = {
        ...standardFieldProps,
    };

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            choices: [],
        });

        this.lastLoadedModelId = null;
        this.lastLoadedViewType = null;
        this.lastLoadedElementType = null;

        useRecordObserver(async (record) => {
            await this.checkAndLoadChoices(record);
        });
    }

    async checkAndLoadChoices(record) {
        const getModelId = (val) => {
            if (!val) return false;
            if (Array.isArray(val)) return val[0];
            if (typeof val === 'object' && val.id !== undefined) return val.id;
            if (typeof val === 'object' && val.resId !== undefined) return val.resId;
            return val;
        };
        const modelId = getModelId(record.data.model_id);
        const viewType = record.data.view_type || "form";
        const elementType = record.data.element_type || "button";

        console.log("[DynamicElementSelection] checkAndLoadChoices:", { modelId, viewType, elementType });

        if (
            this.lastLoadedModelId !== modelId ||
            this.lastLoadedViewType !== viewType ||
            this.lastLoadedElementType !== elementType
        ) {
            this.lastLoadedModelId = modelId;
            this.lastLoadedViewType = viewType;
            this.lastLoadedElementType = elementType;
            await this.loadChoices(record, modelId, viewType, elementType);
        }
    }

    async loadChoices(record, modelId, viewType, elementType) {
        console.log("[DynamicElementSelection] loadChoices called with:", { modelId, viewType, elementType });
        if (!modelId) {
            this.state.choices = [];
            return;
        }

        try {
            const choices = await this.orm.call(
                "access.management.element",
                "get_ui_elements",
                [modelId, viewType, elementType]
            );
            console.log("[DynamicElementSelection] choices loaded:", choices);
            this.state.choices = choices;
        } catch (e) {
            console.error("[DynamicElementSelection] error loading choices:", e);
            this.state.choices = [];
        }
    }

    onChange(ev) {
        this.props.record.update({ [this.props.name]: ev.target.value });
    }
}

export const dynamicElementSelection = {
    component: DynamicElementSelection,
    displayName: "Dynamic Element Selection",
    supportedTypes: ["char"],
    extractProps: ({ attrs }) => ({}),
};

registry.category("fields").add("dynamic_element_selection", dynamicElementSelection);
