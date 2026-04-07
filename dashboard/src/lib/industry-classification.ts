export type IndustryTier = 1 | 2 | 3

export interface CompanyClassification {
  tier: IndustryTier
  description: string
}

export const TIER_LABELS: Record<IndustryTier, { label: string; description: string; color: string }> = {
  1: {
    label: 'Direct Logistics / Transportation / Fleet',
    description: 'Core business involves moving physical things, managing fleets, or operating transportation/supply chain infrastructure',
    color: 'blue',
  },
  2: {
    label: 'Marketplace with Physical Ops',
    description: 'Multi-sided platforms matching supply/demand for physical goods or in-person services',
    color: 'purple',
  },
  3: {
    label: 'Real-World Ops / Physical Economy',
    description: 'Companies operating in the physical world — robotics, energy, real estate, healthcare, construction, hardware/IoT, hospitality, defense',
    color: 'amber',
  },
}

export const INDUSTRY_CLASSIFICATION: Record<string, CompanyClassification> = {
  // --- Tier 1: Direct Logistics / Transportation / Fleet / Supply Chain ---
  'Applied Intuition': { tier: 1, description: 'AV simulation & testing for autonomous vehicles' },
  'Appliedintuition': { tier: 1, description: 'AV simulation & testing for autonomous vehicles' },
  'Aurora Innovation': { tier: 1, description: 'Autonomous trucking / self-driving vehicles' },
  'Coast': { tier: 1, description: 'Fleet fuel cards & spend management' },
  'Curri': { tier: 1, description: 'Construction material delivery marketplace' },
  'Dealerware': { tier: 1, description: 'Fleet management for auto dealers' },
  'DoorDash': { tier: 1, description: 'Food delivery marketplace (3-sided)' },
  'Fleetio': { tier: 1, description: 'Fleet management software' },
  'Flexport': { tier: 1, description: 'Digital freight forwarder / supply chain platform' },
  'Happyrobot.Ai': { tier: 1, description: 'AI agents for logistics/trucking operations' },
  'Kodiak Robotics': { tier: 1, description: 'Autonomous trucking' },
  'Lyft': { tier: 1, description: 'Ride-hailing marketplace' },
  'Motive': { tier: 1, description: 'Fleet IoT / telematics / safety platform' },
  'Pallet': { tier: 1, description: 'AI agents for logistics — scheduling, data entry, load mgmt' },
  'Samsara': { tier: 1, description: 'Fleet IoT / connected operations platform' },
  'Trackonomy': { tier: 1, description: 'Supply chain IoT / asset tracking' },
  'Uber': { tier: 1, description: 'Ride-hailing + delivery marketplace' },
  'Uber Freight': { tier: 1, description: 'Freight brokerage marketplace' },
  'Via Transportation': { tier: 1, description: 'Transit / ride-sharing platform' },

  // --- Tier 2: Marketplace with Physical Operations / Goods ---
  'Airbnb': { tier: 2, description: 'Lodging marketplace (physical properties)' },
  'Babylist': { tier: 2, description: 'Baby product registry & marketplace (physical goods)' },
  'Faire': { tier: 2, description: 'Wholesale B2B marketplace (physical goods)' },
  'Hopper': { tier: 2, description: 'Travel booking marketplace (flights, hotels)' },
  'Jerry.ai': { tier: 2, description: 'Auto services & insurance marketplace' },
  'Jerry.Ai': { tier: 2, description: 'Auto services & insurance marketplace' },
  'NABIS': { tier: 2, description: 'Cannabis distribution / wholesale marketplace' },
  'Shiftsmart': { tier: 2, description: 'Workforce / gig marketplace for physical labor' },
  'Taskrabbit': { tier: 2, description: 'Home services marketplace (physical tasks)' },
  'Thumbtack': { tier: 2, description: 'Home services marketplace' },
  'Traba': { tier: 2, description: 'Staffing marketplace for warehouses & physical labor' },
  'Upwork': { tier: 2, description: 'Freelance services marketplace' },
  'Whatnot': { tier: 2, description: 'Live commerce marketplace (physical collectibles/goods)' },

  // --- Tier 3: Real-World Operations / Physical Economy ---
  'Ando': { tier: 3, description: 'AI workforce optimization for supply chain / labor' },
  'Ando Technologies': { tier: 3, description: 'AI workforce optimization for supply chain / labor' },
  'andotechnologies': { tier: 3, description: 'AI workforce optimization for supply chain / labor' },
  'Anduril Industries': { tier: 3, description: 'Defense tech / autonomous systems' },
  'Apptronik': { tier: 3, description: 'Humanoid robotics' },
  'Base Power': { tier: 3, description: 'Distributed energy / battery storage' },
  'Blank Street': { tier: 3, description: 'Coffee chain (physical retail operations)' },
  'Bright Machines': { tier: 3, description: 'Manufacturing automation / robotics' },
  'broccoli': { tier: 3, description: 'Home services platform' },
  'Canary Technologies': { tier: 3, description: 'Hotel tech / hospitality operations' },
  'Crusoe Energy': { tier: 3, description: 'Energy / AI compute infrastructure' },
  'David Energy': { tier: 3, description: 'Energy grid management / distributed energy' },
  'EliseAI': { tier: 3, description: 'Real estate / property management AI' },
  'Formic': { tier: 3, description: 'Robotics-as-a-service for manufacturing' },
  'Harri': { tier: 3, description: 'Workforce management for restaurants & hospitality' },
  'Kasa': { tier: 3, description: 'Short-term rental / hospitality operations' },
  'Metropolis Technologies': { tier: 3, description: 'Parking & mobility infrastructure' },
  'Neko Health': { tier: 3, description: 'Health screening with physical locations' },
  'Oura': { tier: 3, description: 'Consumer wearable hardware (smart ring)' },
  'Paradigm Robotics': { tier: 3, description: 'Robotics for physical operations' },
  'PermitFlow': { tier: 3, description: 'Construction permit management' },
  'physicalintelligence': { tier: 3, description: 'Foundation models for robotics / physical AI' },
  'Procore': { tier: 3, description: 'Construction management software' },
  'Skild AI': { tier: 3, description: 'Foundation models for robotics' },
  'Sprinter Health': { tier: 3, description: 'Mobile healthcare / field services (in-home care)' },
  'Standard Bots': { tier: 3, description: 'Robotics for manufacturing' },
  'Vannevar Labs': { tier: 3, description: 'Defense tech / intelligence operations' },
  'Verkada': { tier: 3, description: 'Physical security / IoT cameras' },
  'Verkada Inc': { tier: 3, description: 'Physical security / IoT cameras' },
  'Walters Hospitality': { tier: 3, description: 'Events staffing & hospitality operations' },
  'Wonderschool': { tier: 3, description: 'Childcare marketplace (physical locations)' },
}

// Build a case-insensitive lookup index once
const _lowerIndex: Record<string, CompanyClassification> = {}
for (const [name, cls] of Object.entries(INDUSTRY_CLASSIFICATION)) {
  _lowerIndex[name.toLowerCase()] = cls
}

/**
 * Look up a company classification (case-insensitive).
 * Returns undefined if the company is not in the classification map.
 */
export function classifyCompany(companyName: string): CompanyClassification | undefined {
  return _lowerIndex[companyName.toLowerCase()]
}
