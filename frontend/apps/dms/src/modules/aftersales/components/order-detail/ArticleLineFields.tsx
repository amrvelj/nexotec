import { useEffect, useState, type ReactNode } from 'react'
import { Anchor, Group, NumberInput, SimpleGrid, Stack, Text, TextInput } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Badge, ChfInput, SearchPicker, type SearchPickerColumn } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type {
  OrderArticleRead,
  PriceEntry,
  ServiceOrderPositionCreate,
  ServiceOrderPositionRead,
  ServiceOrderPositionUpdate,
} from '../../../../api/types'
import { figureOf, type NumberEntry } from '../../../../shared/numberEntry'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { formatCurrencyChf } from '../../../../shared/format'
import { decimal } from '../../serviceOrderOptions'

/** A price as the advisor typed it, net or gross (decision 15, as for labour): what the field holds. */
interface TypedPrice {
  amount: NumberEntry
  entered: PriceEntry
}

const round2 = (value: number) => Math.round(value * 100) / 100

function otherFigure(amount: number | '', entered: PriceEntry, vatRate: number | null): number | '' {
  if (vatRate === null || amount === '') return ''
  const factor = 1 + vatRate / 100
  return round2(entered === 'net' ? amount * factor : amount / factor)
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
  const [quantityEntry, setQuantity] = useState<NumberEntry>(1)
  const quantity = figureOf(quantityEntry)
  const [typed, setTyped] = useState<TypedPrice | null>(null)
  const typedAmount = typed ? figureOf(typed.amount) : ''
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

  // The search waits for a pause in typing (KAN-1142: the kit's SearchPicker, Mantine's debounce).
  const [q] = useDebouncedValue(query.trim(), 300)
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
    if (!article.unitTakesDecimals && quantity !== '') setQuantity(Math.max(1, Math.ceil(quantity)))
  }

  // What the price fields show: the typed price leads; else the proposal (a new line, or
  // «Vorschlag übernehmen»); else the line's own price as saved.
  const proposal = chosen?.proposal ?? null
  const saved = editing && !backToProposal && typed === null ? position?.unitPrice ?? null : null
  const shown = (entered: PriceEntry): NumberEntry => {
    if (typed) return entered === typed.entered ? typed.amount : otherFigure(typedAmount, typed.entered, vatRate)
    if (saved) return round2(decimal(entered === 'net' ? saved.net : saved.gross))
    if (!editing && proposal) {
      const amount = decimal(proposal.amount)
      return entered === proposal.entered ? round2(amount) : otherFigure(amount, proposal.entered, vatRate)
    }
    return ''
  }
  const typePrice = (entered: PriceEntry) => (amount: NumberEntry) => {
    setBackToProposal(false)
    setTyped({ amount, entered })
  }

  const priceKnown =
    typed !== null
      ? typedAmount !== ''
      : editing
        ? backToProposal || position?.unitPrice != null
        : proposal !== null
  const takesDecimals = chosen ? chosen.unitTakesDecimals : true
  // Typed and refused, not kept out of the field: without its point «0.5» was 5 pieces (KAN-1652).
  const notWhole = !takesDecimals && quantity !== '' && !Number.isInteger(quantity)
  const missing = {
    article: !editing && chosen === null,
    quantity: quantity === '' || quantity <= 0 || notWhole,
    price: (editing || chosen !== null) && !priceKnown,
  }
  const missingText = (field: keyof typeof missing) =>
    showMissing && missing[field]
      ? field === 'quantity' && notWhole
        ? t('common.wholeNumber')
        : t(`serviceOrder.positionDialog.missing.${field}`)
      : undefined

  const unit = chosen?.unit ?? position?.article?.unit ?? null
  const number = chosen?.number ?? position?.article?.number ?? ''

  const createBody = (): ServiceOrderPositionCreate => {
    const body: ServiceOrderPositionCreate = {
      kind: 'article',
      text: text.trim(),
      articleId: chosen?.articleId ?? null,
      quantity: String(quantity),
    }
    if (typed && typedAmount !== '') {
      body.unitPrice = String(typedAmount)
      body.priceEntered = typed.entered
    }
    return body
  }
  const updateBody = (): ServiceOrderPositionUpdate => {
    const body: ServiceOrderPositionUpdate = {}
    if (position && text.trim() !== position.text) body.text = text.trim()
    const before = position?.quantity != null ? decimal(position.quantity) : null
    if (quantity !== '' && quantity !== before) body.quantity = String(quantity)
    if (typed && typedAmount !== '') {
      body.unitPrice = String(typedAmount)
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
  const hitColumns: SearchPickerColumn<OrderArticleRead>[] = [
    { key: 'number', mono: true, render: (article) => article.number },
    {
      key: 'name',
      render: (article, picked) => (
        <Stack gap={0}>
          <Text size="sm" fw={picked ? 600 : undefined}>
            {article.name}
          </Text>
          {marks(article)}
        </Stack>
      ),
    },
    {
      key: 'price',
      numeric: true,
      render: (article) => (article.proposal ? formatCurrencyChf(decimal(article.proposal.amount)) : ''),
    },
  ]
  const fields = (
    <Stack gap="sm">
      {!editing && (
        <Stack gap="xs">
          <SearchPicker<OrderArticleRead>
            label={t('serviceOrder.articleDialog.search')}
            placeholder={t('serviceOrder.articleDialog.searchPlaceholder')}
            query={query}
            onQueryChange={setQuery}
            searching={search.isFetching}
            error={search.isError ? t('serviceOrder.articleDialog.searchError') : missingText('article')}
            answered={q !== '' && search.isSuccess}
            emptyLabel={t('serviceOrder.articleDialog.noHits')}
            hits={hits}
            hitKey={(article) => article.articleId}
            pickedKey={chosen?.articleId ?? null}
            onPick={choose}
            columns={hitColumns}
            hitsTestId="article-hits"
          />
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
              value={quantityEntry}
              onChange={setQuantity}
              min={0}
              decimalScale={3}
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
