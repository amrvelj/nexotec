import { useEffect, useState, type ReactNode } from 'react'
import { Anchor, Group, Loader, NumberInput, Paper, SimpleGrid, Stack, Table, Text, TextInput } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Badge, ChfInput } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type {
  OrderArticleRead,
  PriceEntry,
  ServiceOrderPositionCreate,
  ServiceOrderPositionRead,
  ServiceOrderPositionUpdate,
} from '../../../../api/types'
import { useFieldHint } from '../../../../hooks/useFieldHint'
import { formatCurrencyChf } from '../../../../utils/format'
import { decimal } from '../../serviceOrderOptions'

/** A price as the advisor typed it, net or gross (decision 15, as for labour). '' while emptied. */
interface TypedPrice {
  amount: number | ''
  entered: PriceEntry
}

const round2 = (value: number) => Math.round(value * 100) / 100

function otherFigure(amount: number, entered: PriceEntry, vatRate: number | null): number | '' {
  if (vatRate === null) return ''
  const factor = 1 + vatRate / 100
  return round2(entered === 'net' ? amount * factor : amount / factor)
}

/** The search waits for a pause in typing, as the phone's search does. */
function useDebounced(value: string, delayMs = 300): string {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs)
    return () => clearTimeout(timer)
  }, [value, delayMs])
  return debounced
}

export interface ArticleLine {
  fields: ReactNode
  missing: { article: boolean; quantity: boolean; price: boolean }
  createBody: () => ServiceOrderPositionCreate
  updateBody: () => ServiceOrderPositionUpdate
}

interface Options {
  opened: boolean
  orderId: string
  /** The article line to change; absent for a new one. */
  position?: ServiceOrderPositionRead | null
  vatRate: number | null
  showMissing: boolean
}

/**
 * KAN-964 PR-5 — D13 «Position», kind «Artikel» (slice 2, section 3.3; decisions 122, 141, 184):
 *
 * - the search (`GET /service-orders/{id}/articles?q=`) finds the Betrieb's active articles by our
 *   number, name, manufacturer's or supplier's number (the server's rule, decision 141); each hit
 *   shows its number, name, article group and the price a new line would take now;
 * - what the dialog says of the chosen article (decisions 122, 184): its group, whether it may be
 *   added without asking, «neu, nicht geprüft», «im Haus, wird nicht bestellt» (ruling 192);
 * - the quantity is typed in the article's unit (a unit without decimals takes whole numbers; the
 *   server refuses any other, `parts_quantity_not_whole`, decision 189);
 * - the price is proposed in the order of decision 105 and names its source (ruling 18); left as
 *   proposed, no price is sent and the server takes the proposal of that moment; a typed price
 *   leads, net or gross, and the other figure is shown only;
 * - the purchase price shows only for a reader with «Einkaufspreise sehen» (check 153): the server
 *   leaves it out otherwise, and leaves out a proposal worked out from it (ruling 198);
 * - nothing about supply: no stock figures, «ordered» or «arrived» before AS2-03 and AS2-04.
 */
export function useArticleLine({ opened, orderId, position, vatRate, showMissing }: Options): ArticleLine {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const editing = Boolean(position)

  const [query, setQuery] = useState('')
  const [chosen, setChosen] = useState<OrderArticleRead | null>(null)
  const [text, setText] = useState('')
  const [quantity, setQuantity] = useState<number | ''>(1)
  const [typed, setTyped] = useState<TypedPrice | null>(null)
  const [backToProposal, setBackToProposal] = useState(false)

  useEffect(() => {
    if (!opened) return
    setQuery('')
    setChosen(null)
    setText(position?.text ?? '')
    setQuantity(position?.quantity != null ? decimal(position.quantity) : 1)
    setTyped(null)
    setBackToProposal(false)
  }, [opened, position])

  const q = useDebounced(query.trim())
  const search = useQuery({
    queryKey: ['service-order', orderId, 'articles', q],
    queryFn: () => api.get<OrderArticleRead[]>(`/service-orders/${orderId}/articles?${new URLSearchParams({ q }).toString()}`),
    enabled: opened && !editing && q !== '',
  })

  const choose = (article: OrderArticleRead) => {
    setChosen(article)
    setText(article.name)
    setTyped(null)
    // A unit without decimals takes whole numbers: a fraction typed before is rounded up, never down.
    if (!article.unitTakesDecimals && typeof quantity === 'number') setQuantity(Math.max(1, Math.ceil(quantity)))
  }

  // What the price fields show: the typed price leads; else the proposal (a new line, or
  // «Vorschlag übernehmen»); else the line's own price as saved.
  const proposal = chosen?.proposal ?? null
  const saved = editing && !backToProposal && typed === null ? position?.unitPrice ?? null : null
  const shown = (entered: PriceEntry): number | '' => {
    if (typed) {
      if (typed.amount === '') return ''
      return entered === typed.entered ? typed.amount : otherFigure(typed.amount, typed.entered, vatRate)
    }
    if (saved) return round2(decimal(entered === 'net' ? saved.net : saved.gross))
    if (!editing && proposal) {
      const amount = decimal(proposal.amount)
      return entered === proposal.entered ? round2(amount) : otherFigure(amount, proposal.entered, vatRate)
    }
    return ''
  }
  const typePrice = (entered: PriceEntry) => (value: number | string) => {
    setBackToProposal(false)
    setTyped({ amount: typeof value === 'number' ? value : '', entered })
  }

  const priceKnown =
    typed !== null
      ? typed.amount !== ''
      : editing
        ? backToProposal || position?.unitPrice != null
        : proposal !== null
  const missing = {
    article: !editing && chosen === null,
    quantity: quantity === '' || quantity <= 0,
    price: (editing || chosen !== null) && !priceKnown,
  }
  const missingText = (field: keyof typeof missing) =>
    showMissing && missing[field] ? t(`serviceOrder.positionDialog.missing.${field}`) : undefined

  const unit = chosen?.unit ?? position?.article?.unit ?? null
  const takesDecimals = chosen ? chosen.unitTakesDecimals : true
  const number = chosen?.number ?? position?.article?.number ?? ''

  const createBody = (): ServiceOrderPositionCreate => {
    const body: ServiceOrderPositionCreate = {
      kind: 'article',
      text: text.trim(),
      articleId: chosen?.articleId ?? null,
      quantity: String(quantity),
    }
    if (typed && typed.amount !== '') {
      body.unitPrice = String(typed.amount)
      body.priceEntered = typed.entered
    }
    return body
  }
  const updateBody = (): ServiceOrderPositionUpdate => {
    const body: ServiceOrderPositionUpdate = {}
    if (position && text.trim() !== position.text) body.text = text.trim()
    const before = position?.quantity != null ? decimal(position.quantity) : null
    if (quantity !== '' && quantity !== before) body.quantity = String(quantity)
    if (typed && typed.amount !== '') {
      body.unitPrice = String(typed.amount)
      body.priceEntered = typed.entered
    } else if (backToProposal) {
      body.unitPrice = null
    }
    return body
  }

  const sourceLine = () => {
    if (typed !== null || backToProposal) {
      if (backToProposal) {
        return (
          <Text size="xs" c="dimmed" data-testid="article-price-source">
            {t('serviceOrder.articleDialog.proposalAgain')}
          </Text>
        )
      }
      const canGoBack = editing || proposal !== null
      return canGoBack ? (
        <Anchor
          component="button"
          type="button"
          size="xs"
          onClick={() => {
            setTyped(null)
            setBackToProposal(editing)
          }}
        >
          {t('serviceOrder.positionDialog.useProposal')}
        </Anchor>
      ) : null
    }
    if (editing) {
      return position?.priceSource ? (
        <Group gap="xs">
          <Text size="xs" c="dimmed" data-testid="article-price-source">
            {t('serviceOrder.articleDialog.source', { source: t(`serviceOrder.articlePriceSource.${position.priceSource}`) })}
          </Text>
          {position.priceSource === 'typed' && (
            <Anchor component="button" type="button" size="xs" onClick={() => setBackToProposal(true)}>
              {t('serviceOrder.positionDialog.useProposal')}
            </Anchor>
          )}
        </Group>
      ) : null
    }
    if (!chosen) return null
    return (
      <Text size="xs" c="dimmed" data-testid="article-price-source">
        {proposal
          ? t('serviceOrder.articleDialog.proposal', {
              source: t(`serviceOrder.articlePriceSource.${proposal.source}`),
              entered: t(`serviceOrder.articleDialog.entered.${proposal.entered}`),
            })
          : t('serviceOrder.articleDialog.noProposal')}
      </Text>
    )
  }

  const marks = (article: { articleGroupName?: string; mayAddWithoutAsking?: boolean; isUnchecked?: boolean; inHouse: boolean }) => (
    <Group gap={6}>
      {article.articleGroupName && (
        <Text size="xs" c="dimmed">
          {article.articleGroupName}
        </Text>
      )}
      {article.mayAddWithoutAsking && <Badge tone="success">{t('serviceOrder.articleDialog.withoutAsking')}</Badge>}
      {article.isUnchecked && <Badge tone="warning">{t('serviceOrder.articleDialog.unchecked')}</Badge>}
      {article.inHouse && <Badge tone="slate">{t('serviceOrder.articleDialog.inHouse')}</Badge>}
    </Group>
  )

  const hits = search.data ?? []
  const fields = (
    <Stack gap="sm">
      {!editing && (
        <Stack gap="xs">
          <TextInput
            label={t('serviceOrder.articleDialog.search')}
            placeholder={t('serviceOrder.articleDialog.searchPlaceholder')}
            value={query}
            onChange={(e) => setQuery(e.currentTarget.value)}
            rightSection={search.isFetching ? <Loader size="xs" /> : null}
            error={search.isError ? t('serviceOrder.articleDialog.searchError') : missingText('article')}
            data-autofocus
          />
          {q !== '' && search.isSuccess && hits.length === 0 && (
            <Text size="xs" c="dimmed">
              {t('serviceOrder.articleDialog.noHits')}
            </Text>
          )}
          {hits.length > 0 && (
            <Paper withBorder radius="sm" mah={240} style={{ overflowY: 'auto' }}>
              <Table highlightOnHover verticalSpacing={6} data-testid="article-hits">
                <Table.Tbody>
                  {hits.map((article) => (
                    <Table.Tr
                      key={article.articleId}
                      onClick={() => choose(article)}
                      style={{ cursor: 'pointer' }}
                      aria-selected={chosen?.articleId === article.articleId}
                    >
                      <Table.Td ff="monospace">{article.number}</Table.Td>
                      <Table.Td>
                        <Stack gap={0}>
                          <Text size="sm" fw={chosen?.articleId === article.articleId ? 600 : undefined}>
                            {article.name}
                          </Text>
                          {marks(article)}
                        </Stack>
                      </Table.Td>
                      <Table.Td ta="right" style={{ whiteSpace: 'nowrap' }}>
                        {article.proposal ? formatCurrencyChf(decimal(article.proposal.amount)) : ''}
                      </Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </Paper>
          )}
        </Stack>
      )}
      {(chosen || editing) && (
        <>
          {chosen && <div data-testid="article-chosen">{marks(chosen)}</div>}
          {editing && position?.article?.inHouse && marks({ inHouse: true })}
          <TextInput
            {...hint(t('serviceOrder.positionDialog.text'), t('serviceOrder.articleDialog.textHint'))}
            value={text}
            onChange={(e) => setText(e.currentTarget.value)}
            maxLength={1000}
          />
          <TextInput label={t('serviceOrder.articleDialog.number')} value={number} readOnly />
          <SimpleGrid cols={4} spacing="sm">
            <NumberInput
              label={t('serviceOrder.positionDialog.quantity')}
              value={quantity}
              onChange={(value) => setQuantity(typeof value === 'number' ? value : '')}
              min={0}
              decimalScale={takesDecimals ? 3 : 0}
              decimalSeparator="."
              thousandSeparator="'"
              required
              error={missingText('quantity')}
            />
            <TextInput label={t('serviceOrder.articleDialog.unit')} value={unit ?? ''} readOnly />
            <ChfInput
              {...hint(t('serviceOrder.articleDialog.priceNet'), t('serviceOrder.positionDialog.priceLeads'))}
              value={shown('net')}
              onChange={typePrice('net')}
              min={0}
              error={missingText('price')}
            />
            <ChfInput
              {...hint(t('serviceOrder.articleDialog.priceGross'), t('serviceOrder.positionDialog.grossPreview'))}
              value={shown('gross')}
              onChange={typePrice('gross')}
              min={0}
            />
          </SimpleGrid>
          {sourceLine()}
          {chosen?.purchasePrice != null && (
            <Text size="xs" c="dimmed" data-testid="article-purchase-price">
              {t('serviceOrder.articleDialog.purchasePrice', { amount: formatCurrencyChf(decimal(chosen.purchasePrice)) })}
            </Text>
          )}
        </>
      )}
    </Stack>
  )

  return { fields, missing, createBody, updateBody }
}
