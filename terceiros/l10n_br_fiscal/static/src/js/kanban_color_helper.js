/** @odoo-module **/
/*
 * Restaura o helper `kanban_color(value)` no contexto de templates OWL de kanban.
 *
 * Motivo: O Odoo 19 removeu a função global `kanban_color()` que existia até o 18.
 * Módulos legados que a usam quebram com "ctx.kanban_color is not a function".
 * Em vez de reescrever cada template legado (perdendo funcionalidade), aqui
 * plugamos o helper de volta patchando o prototype de KanbanRecord.
 *
 * Comportamento: retorna a classe CSS `oe_kanban_color_N` onde N é 0..9,
 * exatamente como no comportamento histórico do Odoo <=18. As classes CSS
 * `oe_kanban_color_0` ... `oe_kanban_color_9` continuam existindo no core do 19.
 */

import { KanbanRecord } from "@web/views/kanban/kanban_record";
import { patch } from "@web/core/utils/patch";

const NB_KANBAN_COLORS = 10;

function kanbanColor(value) {
    const index = Number(value) || 0;
    // Aceita índices arbitrários usando módulo, garantindo faixa 0-9
    const normalized = ((index % NB_KANBAN_COLORS) + NB_KANBAN_COLORS) % NB_KANBAN_COLORS;
    return `oe_kanban_color_${normalized}`;
}

patch(KanbanRecord.prototype, {
    /**
     * Torna `kanban_color` acessível dentro do t-attf-class dos templates,
     * como era feito no Odoo 16/17/18.
     */
    get kanban_color() {
        return kanbanColor;
    },
});
