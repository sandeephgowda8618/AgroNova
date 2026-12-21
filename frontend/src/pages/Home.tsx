import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { BlurText } from '@/components/Animated'
import { Icon } from '@/components/Icon'
import { LeafScanIllustration, MarketIllustration, VoiceIllustration } from '@/components/Illustrations'
import { PriceTile } from '@/components/PriceTile'
import { useCropName, useProfile } from '@/lib/queries'

function greetingKey(hour: number): [string, string] {
  if (hour < 12) return ['home.morning', 'Good morning']
  if (hour < 17) return ['home.afternoon', 'Good afternoon']
  return ['home.evening', 'Good evening']
}

export function Home() {
  const { t } = useTranslation()
  const profile = useProfile()
  const cropName = useCropName()
  const [gk, gd] = greetingKey(new Date().getHours())
  const name = profile.data?.display_name?.split(' ')[0]
  const greeting = name ? `${t(gk, gd)}, ${name}` : t(gk, gd)
  const crops = (profile.data?.crop_codes ?? []).slice(0, 3)
  const loc = profile.data?.location

  return (
    <>
      <section className="page pt-10 pb-12 sm:pt-20 sm:pb-16">
        <p className="eyebrow mb-3">{new Intl.DateTimeFormat(undefined, { weekday: 'long', day: 'numeric', month: 'long' }).format(new Date())}</p>
        <h1 className="font-display text-hero font-medium text-charcoal">
          <BlurText key={greeting} text={greeting} className="inline" />
        </h1>
        <p className="prose-measure mt-5 text-xl text-pewter">
          {t('home.lead', 'Ask anything about your crops, in your own language. Speak or type.')}
        </p>
        <div className="mt-8 flex flex-wrap items-center gap-4">
          <Link to="/assistant?voice=1" className="group inline-flex min-h-16 items-center gap-4 rounded-full bg-forest py-2 pr-7 pl-2 text-lg font-medium text-white hover:bg-forest-deep">
            <span className="grid size-12 place-items-center rounded-full bg-lime text-forest transition-transform group-hover:scale-105">
              <Icon name="mic" size={24} />
            </span>
            {t('home.speak', 'Tap and speak')}
          </Link>
          <Link to="/assistant" className="btn-quiet">{t('home.type', 'Type a question')}</Link>
        </div>
      </section>

      <section className="page" aria-labelledby="tools">
        <h2 id="tools" className="sr-only">{t('home.tools', 'Tools')}</h2>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Link to="/diagnose" className="card group flex min-h-72 flex-col justify-between bg-peach transition-transform hover:-translate-y-0.5 lg:row-span-2 lg:min-h-[36rem] lg:rounded-hero">
            <div>
              <p className="eyebrow text-graphite">{t('home.diagnoseEyebrow', 'Crop doctor')}</p>
              <h3 className="mt-2 font-display text-3xl font-medium lg:text-4xl">{t('home.diagnoseTitle', 'Is your leaf sick? Take a photo.')}</h3>
              <p className="mt-3 text-graphite">{t('home.diagnoseBody', 'Get a likely cause in seconds, with advice from trusted sources.')}</p>
            </div>
            <LeafScanIllustration className="mx-auto mt-6 w-56 lg:w-72" />
            <span className="btn-link mt-4">{t('home.diagnoseCta', 'Check a leaf')} <Icon name="arrowRight" size={18} /></span>
          </Link>
          <Link to="/prices" className="card group flex min-h-64 flex-col justify-between bg-sky transition-transform hover:-translate-y-0.5">
            <div>
              <p className="eyebrow text-graphite">{t('home.pricesEyebrow', 'Mandi prices')}</p>
              <h3 className="mt-2 font-display text-2xl font-medium">{t('home.pricesTitle', 'Today\'s prices and where they are heading.')}</h3>
            </div>
            <MarketIllustration className="ml-auto w-40" />
          </Link>
          <Link to="/assistant" className="card group flex min-h-64 flex-col justify-between bg-sage transition-transform hover:-translate-y-0.5">
            <div>
              <p className="eyebrow text-graphite">{t('home.assistantEyebrow', 'Farm assistant')}</p>
              <h3 className="mt-2 font-display text-2xl font-medium">{t('home.assistantTitle', 'Answers with sources you can check.')}</h3>
            </div>
            <VoiceIllustration className="ml-auto w-36" />
          </Link>
          <Link to="/community" className="card flex min-h-48 flex-col justify-between bg-bone transition-transform hover:-translate-y-0.5">
            <h3 className="font-display text-2xl font-medium">{t('home.communityTitle', 'Ask farmers and experts near you.')}</h3>
            <span className="btn-link">{t('home.communityCta', 'Open community')} <Icon name="arrowRight" size={18} /></span>
          </Link>
          <Link to="/dealers" className="card flex min-h-48 flex-col justify-between bg-moss transition-transform hover:-translate-y-0.5">
            <h3 className="font-display text-2xl font-medium">{t('home.dealersTitle', 'Find verified seed and input dealers.')}</h3>
            <span className="btn-link">{t('home.dealersCta', 'See dealers nearby')} <Icon name="arrowRight" size={18} /></span>
          </Link>
        </div>
      </section>

      <section className="band mt-14 py-14 sm:mt-20 sm:py-20" aria-labelledby="your-crops">
        <div className="page">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="eyebrow">{t('home.cropsEyebrow', 'Your crops')}</p>
              <h2 id="your-crops" className="mt-1 font-display text-title font-medium">{t('home.cropsTitle', 'Prices near you today')}</h2>
            </div>
            <Link to="/prices" className="btn-link">{t('home.allPrices', 'All prices')} <Icon name="arrowRight" size={18} /></Link>
          </div>
          {crops.length && loc ? (
            <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {crops.map((c) => <PriceTile key={c} crop={c} name={cropName(c)} loc={loc} />)}
            </div>
          ) : (
            <div className="mt-8 rounded-card bg-white p-6 sm:p-[30px]">
              <p className="prose-measure text-graphite">{t('home.cropsEmpty', 'Add your crops and location to your profile to see prices from the markets closest to you.')}</p>
              <Link to="/profile" className="btn-primary mt-5">{t('home.completeProfile', 'Complete your profile')}</Link>
            </div>
          )}
        </div>
      </section>
    </>
  )
}
