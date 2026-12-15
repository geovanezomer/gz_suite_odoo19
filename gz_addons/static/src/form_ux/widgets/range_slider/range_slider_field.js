import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { formatFloat, formatInteger } from "@web/views/fields/formatters";
import { parseFloat, parseInteger } from "@web/views/fields/parsers";

import { Component, useState } from "@odoo/owl";

/**
 * `widget="range"` - a slider paired with the numeric box it drives.
 *
 * For a bounded number (a percentage, a gap, a weight, a score) a slider says
 * "this has a range and you are here in it"; a bare input says nothing. The
 * number box stays editable, because a slider alone cannot express 37.
 *
 *   <field name="discount" widget="range"
 *          options="{'min': 0, 'max': 100, 'step': 5, 'unit': '%'}"/>
 */
export class RangeSliderField extends Component {
    static template = "baha_form_ux.RangeSliderField";
    static props = {
        ...standardFieldProps,
        min: { type: Number, optional: true },
        max: { type: Number, optional: true },
        step: { type: Number, optional: true },
        unit: { type: String, optional: true },
        digits: { type: Array, optional: true },
    };
    static defaultProps = {
        min: 0,
        max: 100,
        step: 1,
        unit: "",
    };

    setup() {
        // The thumb has to track the pointer, but writing to the record on
        // every `input` event re-renders the form (and fires onchanges) dozens
        // of times per drag. Hold the value locally while dragging and commit
        // once on release.
        this.state = useState({ dragging: null });
    }

    get isFloat() {
        return this.props.record.fields[this.props.name].type === "float";
    }

    get value() {
        if (this.state.dragging !== null) {
            return this.state.dragging;
        }
        return this.props.record.data[this.props.name] ?? this.props.min;
    }

    get displayValue() {
        const options = { digits: this.props.digits };
        return this.isFloat ? formatFloat(this.value, options) : formatInteger(this.value);
    }

    /** Fraction of the track that is filled, for the readonly rendering. */
    get fillRatio() {
        const span = this.props.max - this.props.min;
        if (!span) {
            return 0;
        }
        const ratio = (this.value - this.props.min) / span;
        return Math.min(1, Math.max(0, ratio));
    }

    commit(rawValue) {
        let parsed;
        try {
            parsed = this.isFloat ? parseFloat(rawValue) : parseInteger(rawValue);
        } catch {
            // Not a number the user's locale understands - drop the edit and
            // let the field re-render from the record.
            this.state.dragging = null;
            return;
        }
        const clamped = Math.min(this.props.max, Math.max(this.props.min, parsed));
        this.state.dragging = null;
        this.props.record.update({ [this.props.name]: clamped });
    }

    onSlide(ev) {
        this.state.dragging = Number(ev.target.value);
    }

    onSlideEnd(ev) {
        this.commit(ev.target.value);
    }

    onNumberChange(ev) {
        this.commit(ev.target.value);
    }
}

export const rangeSliderField = {
    component: RangeSliderField,
    displayName: _t("Slider"),
    supportedTypes: ["integer", "float"],
    supportedOptions: [
        { label: _t("Minimum"), name: "min", type: "number" },
        { label: _t("Maximum"), name: "max", type: "number" },
        { label: _t("Step"), name: "step", type: "number" },
        { label: _t("Unit"), name: "unit", type: "string" },
        { label: _t("Digits"), name: "digits", type: "digits" },
    ],
    extractProps: ({ attrs, options }) => {
        let digits;
        if (attrs.digits) {
            digits = JSON.parse(attrs.digits);
        } else if (options.digits) {
            digits = options.digits;
        }
        return {
            min: options.min !== undefined ? Number(options.min) : undefined,
            max: options.max !== undefined ? Number(options.max) : undefined,
            step: options.step !== undefined ? Number(options.step) : undefined,
            unit: options.unit,
            digits,
        };
    },
};

// Nome PREFIXADO (07/09/2026): o original registra como
// "range". `range` em especial é genérico demais — se o Odoo
// ou outro módulo registrar o mesmo nome, um sobrescreve o
// outro em silêncio e o campo passa a renderizar errado sem
// erro nenhum. Prefixo é barato agora e impossível depois,
// quando houver views usando o nome antigo.
registry.category("fields").add("gz_range", rangeSliderField);
