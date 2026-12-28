import { describe, expect, it as test } from 'vitest'
import de from './locales/de'
import fr from './locales/fr'
import it from './locales/it'
import en from './locales/en'

// KAN-1783: the notice of a request the server has not answered in 30 s (KAN-1688, `common.overlay.noAnswer`)
// stands in a dialog and, since KAN-1700, on the wizard's page (the onboarding of a new Betrieb), which is no
// window. It says only that the user need not wait longer (the hold has let go: ✕ and «Abbrechen» in a dialog, «Neu
// beginnen» or another page in the wizard), and keeps the advice to check whether the entry arrived.

type LocaleTree = { [key: string]: string | LocaleTree }

const notice = (tree: LocaleTree) => ((tree.common as LocaleTree).overlay as LocaleTree).noAnswer as string

describe('the no-answer notice fits a page and a dialog (KAN-1783)', () => {
  test('it reads the wording of KAN-1783 in every language', () => {
    expect({ de: notice(de), fr: notice(fr), it: notice(it), en: notice(en) }).toEqual({
      de: 'Noch keine Antwort vom Server. Sie müssen nicht länger warten. Prüfen Sie zuerst, ob die Eingabe angekommen ist, bevor Sie es noch einmal versuchen.',
      fr: 'Toujours pas de réponse du serveur. Vous n\'êtes pas obligé d\'attendre plus longtemps. Vérifiez d\'abord que la saisie a bien été transmise avant de réessayer.',
      it: 'Ancora nessuna risposta dal server. Non è necessario attendere oltre. Prima di riprovare, verifichi che i dati inseriti siano arrivati.',
      en: 'Still no answer from the server. You need not wait any longer. Before you try again, check whether your entry got through.',
    })
  })

  test('no language names a window', () => {
    const named = Object.entries({ de, fr, it, en }).filter(([, tree]) => /fenster|fenêtre|finestra|window/i.test(notice(tree)))
    expect(named.map(([lng]) => lng)).toEqual([])
  })
})
