import { useTranslation } from 'react-i18next'
import { PageSkeleton, type PageSkeletonProps } from '@nexotec/ui-kit'

/** A page while its record or its code is on its way (KAN-946): the shape of what comes, never a spinner. */
export function PageLoading({ shape }: Pick<PageSkeletonProps, 'shape'>) {
  const { t } = useTranslation()
  return <PageSkeleton label={t('common.loading')} shape={shape} />
}
