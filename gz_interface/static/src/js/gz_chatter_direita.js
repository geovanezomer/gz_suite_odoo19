/** @odoo-module **/

/**
 * Chatter SEMPRE à direita, em vez de o Odoo decidir.
 *
 * O Odoo escolhe sozinho entre pôr o chatter ao lado do formulário ou
 * embaixo dele, conforme a largura disponível. A escolha muda quando a
 * janela muda — e numa tela de fatura com 127 linhas, ver o chatter
 * saltar para baixo no meio do trabalho é desnorteante.
 *
 * Fixar à direita torna a tela previsível, e conversa com o
 * redimensionamento do `chatter_resizer.js`: só faz sentido arrastar a
 * largura de um painel que está sempre no mesmo lugar.
 *
 * Faz patch no `FormCompiler`, alvo diferente do `FormRenderer` usado
 * pelos outros arquivos deste módulo — não há colisão.
 *
 * Derivado de `chatter_sidebar_right_tspl`, de Techno Stellar (LGPL-3).
 * Ver ORIGEM.md.
 */

import { SIZES } from "@web/core/ui/ui_service";
import { patch } from "@web/core/utils/patch";
import { setAttributes } from "@web/core/utils/xml";
import { session } from "@web/session";
import { FormCompiler } from "@web/views/form/form_compiler";

const chatterFixoADireita = () => Boolean(session.gz_chatter_direita);

patch(FormCompiler.prototype, {
    compileForm(node, params) {
        const form = super.compileForm(...arguments);
        if (!chatterFixoADireita()) {
            return form;
        }

        form.classList.add("o_gz_chatter_direita");
        if (form.classList.contains("o_form_nosheet")) {
            return form;
        }

        form.setAttribute(
            "t-attf-class",
            `{{__comp__.props.record.isInEdition ? 'o_form_editable' : 'o_form_readonly'}} d-flex d-print-block {{ __comp__.uiService.size < ${SIZES.MD} ? "flex-column" : "flex-nowrap h-100" }} {{ __comp__.props.record.dirty ? 'o_form_dirty' : !__comp__.props.record.isNew ? 'o_form_saved' : '' }}`
        );
        return form;
    },

    compile(node, params) {
        const res = super.compile(...arguments);
        if (!chatterFixoADireita()) {
            return res;
        }

        const chatterContainer = res.querySelector(
            ".o-mail-Form-chatter:not(.o-isInFormSheetBg), .o-mail-ChatterContainer:not(.o-isInFormSheetBg)"
        );
        if (!chatterContainer) {
            return res;
        }

        const chatterComponent = chatterContainer.querySelector(
            "t[t-component='__comp__.mailComponents.Chatter']"
        );
        if (chatterComponent) {
            setAttributes(chatterComponent, {
                isInFormSheetBg: "false",
                isChatterAside: "true",
            });
        }

        // Force a single visible aside chatter container instead of letting
        // Odoo switch between side, combo, and bottom chatter variants.
        setAttributes(chatterContainer, {
            "t-if": "!__comp__.env.inDialog",
            "t-attf-class": "o-aside w-print-100",
        });

        for (const secondaryChatter of res.querySelectorAll(".o-isInFormSheetBg.o-mail-Form-chatter, .o-isInFormSheetBg.o-mail-ChatterContainer")) {
            setAttributes(secondaryChatter, {
                "t-if": "false",
            });
        }

        const attachmentPreview = res.querySelector(".o_attachment_preview");
        if (attachmentPreview) {
            setAttributes(attachmentPreview, {
                "t-if": "false",
            });
        }

        return res;
    },
});
