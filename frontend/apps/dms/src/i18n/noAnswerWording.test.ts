import { describe, expect, it as test } from 'vitest'
import de from './locales/de'
import fr from './locales/fr'
import it from './locales/it'
import en from './locales/en'

// KAN-1783: the notice of a request the server has not answered in 30 s (KAN-1688, `common.overlay.noAnswer`)
// stands in a dialog and, since KAN-1700, on the wizard's page (the onboarding of a new Betrieb), which is no
// window. It names what both offer, «abbrechen», and keeps the advice to check whether the entry arrived.

type LocaleTree = { [key: string]: string | LocaleTree }

const notice = (tree: LocaleTree) => ((tree.common as LocaleTree).overlay as LocaleTree).noAnswer as string

describe('the no-answer notice fits a page and a dialog (KAN-1783)', () => {
  test('it reads the wording of KAN-1783 in every language', () => {
    expect({ de: notice(de), fr: notice(fr), it: notice(it), en: notice(en) }).toEqual({
      de: 'Noch keine Antwort vom Server. Sie können warten oder abbrechen. Prüfen Sie dann zuerst, ob die Eingabe angekommen ist, bevor Sie es noch einmal versuchen.',
      fr: 'Toujours pas de réponse du serveur. Vous pouvez attendre ou annuler. Vérifiez alors que la saisie a bien été transmise avant de réessayer.',
      it: 'Ancora nessuna risposta dal server. Può attendere o annullare. In tal caso, prima di riprovare, verifichi che i dati inseriti siano arrivati.',
      en: 'Still no answer from the server. You can wait or cancel. If you cancel, check whether your entry got through before you try again.',
    })
  })

  test('no language names a window', () => {
    const named = Object.entries({ de, fr, it, en }).filter(([, tree]) => /fenster|fenêtre|finestra|window/i.test(notice(tree)))
    expect(named.map(([lng]) => lng)).toEqual([])
  })
})
