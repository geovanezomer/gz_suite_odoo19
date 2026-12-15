import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { useColorPicker } from "@web/core/color_picker/color_picker";

import { Component, onWillUpdateProps, useState } from "@odoo/owl";

/**
 * `widget="color_swatch"` - a char field holding a CSS colour, shown as a
 * swatch plus its value, opening Odoo's own colour picker popover.
 *
 * Core ships two colour widgets and neither fits a settings-style form:
 * `widget="color"` is a bare `<input type="color">` (the OS picker, no value
 * shown, no palette) and `widget="color_picker"` stores one of the twelve
 * kanban colour *indexes*, not a colour. This one stores the literal value
 * ("#1F7A8C", "rgba(...)"), so it can be fed straight into a style or a report.
 *
 *   <field name="brand_color" widget="color_swatch"/>
 *   <field name="brand_color" widget="color_swatch" options="{'gradient': true}"/>
 */
export class ColorSwatchField extends Component {
    static template = "baha_form_ux.ColorSwatchField";
    static props = {
        ...standardFieldProps,
        gradient: { type: Boolean, optional: true },
        placeholder: { type: String, optional: true },
    };
    static defaultProps = {
        gradient: false,
    };

    setup() {
        // The picker mutates `state.selectedColor` as the user moves through
        // the palette; the record is only written on `applyColor`, so a
        // hover-preview never dirties the form.
        this.pickerState = useState({
            selectedColor: this.currentColor,
            defaultTab: "solid",
        });
        this.committedColor = this.currentColor;

        onWillUpdateProps((nextProps) => {
            const next = nextProps.record.data[nextProps.name] || "";
            if (next !== this.committedColor) {
                this.pickerState.selectedColor = next;
                this.committedColor = next;
            }
        });

        useColorPicker("root", {
            state: this.pickerState,
            enabledTabs: this.props.gradient
                ? ["solid", "custom", "gradient"]
                : ["solid", "custom"],
            getUsedCustomColors: () => [],
            // Empty prefix: the picker hands back the colour itself rather
            // than a `bg-`/`text-` utility class name.
            colorPrefix: "",
            applyColor: (color) => this.apply(color),
            applyColorPreview: (color) => {
                this.pickerState.selectedColor = color;
            },
            applyColorResetPreview: () => {
                this.pickerState.selectedColor = this.committedColor;
            },
        });
    }

    get currentColor() {
        return this.props.record.data[this.props.name] || "";
    }

    /** What the swatch paints. Empty reads as the checkerboard, not as white. */
    get swatchStyle() {
        const color = this.pickerState.selectedColor;
        return color
            ? `background: ${color};`
            : "background-image: url(/web/static/img/transparent.png);";
    }

    get label() {
        return this.pickerState.selectedColor || this.props.placeholder || _t("Select Color");
    }

    apply(color) {
        this.pickerState.selectedColor = color;
        this.committedColor = color;
        this.props.record.update({ [this.props.name]: color });
    }

    clear(ev) {
        // The clear button sits inside the element the picker is anchored on,
        // so the click must not also open the popover.
        ev.stopPropagation();
        this.pickerState.selectedColor = "";
        this.committedColor = "";
        this.props.record.update({ [this.props.name]: false });
    }
}

export const colorSwatchField = {
    component: ColorSwatchField,
    displayName: _t("Colour swatch"),
    supportedTypes: ["char"],
    supportedOptions: [
        { label: _t("Allow gradients"), name: "gradient", type: "boolean" },
    ],
    extractProps: ({ options, placeholder }) => ({
        gradient: Boolean(options.gradient),
        placeholder,
    }),
};

// Nome PREFIXADO (07/09/2026): o original registra como
// "color_swatch". `range` em especial é genérico demais — se o Odoo
// ou outro módulo registrar o mesmo nome, um sobrescreve o
// outro em silêncio e o campo passa a renderizar errado sem
// erro nenhum. Prefixo é barato agora e impossível depois,
// quando houver views usando o nome antigo.
registry.category("fields").add("gz_color_swatch", colorSwatchField);
