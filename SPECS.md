# YieldPilot - AI-Driven DeFi Yield Optimizer

## Specs v1.0

---

## 1. Vision

Un agent autonome qui maximise le rendement DeFi d'un portefeuille en analysant en continu l'ensemble des vaults disponibles, en prédisant les tendances de yield, et en réallouant les fonds de manière optimale — le tout avec une UX frictionless (connect wallet, choose profile, let it run).

**Philosophie** : Être early, pas réactif. Capturer le yield avant que le TVL dilue les rendements. Sortir avant que les incentives s'arrêtent.

---

## 2. Architecture Haut Niveau

```
┌─────────────────────────────────────────────────────────────────┐
│                        FRONTEND (Next.js)                       │
│  ┌──────────┐  ┌──────────────┐  ┌───────────┐  ┌───────────┐  │
│  │ Connect  │  │ Risk Profile │  │ Dashboard │  │ Activity  │  │
│  │ Wallet   │  │ Selector     │  │ & P&L     │  │ Feed      │  │
│  └──────────┘  └──────────────┘  └───────────┘  └───────────┘  │
└────────────────────────────┬────────────────────────────────────┘
                             │ API
┌────────────────────────────▼────────────────────────────────────┐
│                      BACKEND (Python/FastAPI)                    │
│                                                                  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │                   ORCHESTRATOR (Core Loop)                │    │
│  │  Toutes les heures :                                      │    │
│  │  1. Collect → 2. Analyze → 3. Predict → 4. Optimize      │    │
│  │  → 5. Decide → 6. Execute                                │    │
│  └──────┬──────────┬──────────┬──────────┬─────────┬────────┘    │
│         │          │          │          │         │              │
│  ┌──────▼───┐ ┌────▼────┐ ┌──▼────┐ ┌───▼──┐ ┌───▼────┐       │
│  │ Data     │ │ Scoring │ │Predict│ │Alloc │ │Execute │       │
│  │ Collector│ │ Engine  │ │Engine │ │Engine│ │Engine  │       │
│  └──────────┘ └─────────┘ └───────┘ └──────┘ └────────┘       │
│                                                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │                  INTELLIGENCE LAYER                        │   │
│  │  ┌────────────┐  ┌──────────────┐  ┌──────────────────┐  │   │
│  │  │ Signal     │  │ Claude AI    │  │ Governance       │  │   │
│  │  │ Aggregator │  │ Analyzer     │  │ & Incentive      │  │   │
│  │  │            │  │              │  │ Tracker          │  │   │
│  │  └────────────┘  └──────────────┘  └──────────────────┘  │   │
│  └──────────────────────────────────────────────────────────┘   │
│                                                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │                     DATA LAYER                             │   │
│  │  PostgreSQL │ Redis (cache) │ TimescaleDB (timeseries)    │   │
│  └──────────────────────────────────────────────────────────┘   │
└──────────────────────────────────────────────────────────────────┘
                             │
                             │ Web3 (ethers.js / web3.py)
                             ▼
┌──────────────────────────────────────────────────────────────────┐
│                      BLOCKCHAIN LAYER                             │
│  ┌──────────┐  ┌──────────┐  ┌────────┐  ┌──────────────────┐  │
│  │ ERC-4626 │  │ Bridge   │  │ DEX    │  │ Protocol-specific│  │
│  │ Vaults   │  │ (Li.Fi)  │  │ Swaps  │  │ Contracts        │  │
│  └──────────┘  └──────────┘  └────────┘  └──────────────────┘  │
└──────────────────────────────────────────────────────────────────┘
```

---

## 3. Modules Détaillés

### 3.1 Data Collector

**Responsabilité** : Agréger les données de tous les vaults disponibles en temps réel.

**Sources de données (par priorité)** :

| Source | Usage | Fréquence polling | Données clés |
|--------|-------|-------------------|--------------|
| DefiLlama `/pools` | Discovery principal | 15 min | APY, TVL, mu/sigma, predictions, 19k+ pools |
| DefiLlama `/chart/{pool}` | Historique APY | 1h (pools surveillés) | APY/TVL timeseries |
| Beefy API `/vaults` + `/apy/breakdown` | Vaults auto-compound | 30 min | Breakdown trading/vault APR |
| Yearn yDaemon | Vaults Yearn V3 | 30 min | Forward APR, risk score, composite APR |
| vaults.fyi `/detailed-vaults` | Risk scoring + tx prep | 30 min | Risk scores multi-dim, curators |
| On-chain (RPC) | TVL real-time, events | Subscriptions | Deposit/Withdraw events, TVL changes |

**Normalisation** : Tous les vaults normalisés dans un schéma unifié :

```python
@dataclass
class VaultSnapshot:
    # Identité
    vault_id: str              # DefiLlama pool UUID ou combo chain:protocol:address
    chain: str                 # ethereum, arbitrum, base, sonic...
    protocol: str              # aave-v3, morpho, yearn-v3, beefy...
    address: str               # Contract address
    name: str                  # Human-readable name
    symbol: str                # Token symbol (e.g., "USDC", "WETH")
    underlying_tokens: list    # Tokens dans le vault

    # Rendement
    apy_total: float           # APY total actuel (%)
    apy_base: float            # APY de base (lending, fees)
    apy_reward: float          # APY incentives/rewards
    apy_1d: float              # APY moyenné 1 jour
    apy_7d: float              # APY moyenné 7 jours
    apy_30d: float             # APY moyenné 30 jours
    apy_trend_1d: float        # Variation APY sur 1j (%)
    apy_trend_7d: float        # Variation APY sur 7j (%)
    apy_trend_30d: float       # Variation APY sur 30j (%)

    # Statistiques (DefiLlama)
    mu: float                  # Rendement moyen (distribution)
    sigma: float               # Volatilité du rendement
    prediction_class: str      # "Stable/Up", "Down", etc.
    prediction_probability: float  # 0-100

    # Risque
    tvl_usd: float             # Total Value Locked
    tvl_trend_7d: float        # Variation TVL 7j (%)
    il_risk: str               # "no", "yes" (impermanent loss)
    exposure: str              # "single", "multi"
    is_stablecoin: bool
    risk_score: dict           # Scores par dimension (protocol, tvl, asset...)

    # Métadonnées
    erc4626_compliant: bool    # Si on peut utiliser l'interface standard
    deposit_token: str         # Token à déposer
    receipt_token: str         # Token reçu (pour yield stacking)
    has_lock: bool             # Période de lock ?
    lock_duration: int         # Durée lock en secondes
    min_deposit: float         # Dépôt minimum
    fees: dict                 # {deposit: %, withdraw: %, performance: %}

    # Timestamp
    updated_at: datetime
```

**Filtrage initial** (réduire le bruit) :
- TVL >= $500k (liquidité suffisante)
- APY > 0.5% (sinon pas intéressant)
- Pas de pools "retired" ou "paused"
- Protocol actif depuis > 30 jours (éviter les rugs)

**Stockage** :
- PostgreSQL : vault metadata, snapshots horaires
- TimescaleDB (extension PG) : timeseries APY/TVL pour analyse tendancielle
- Redis : cache des données live, rate limiting

---

### 3.2 Scoring Engine

**Responsabilité** : Attribuer un score composite à chaque vault pour l'allocation.

**Dimensions du score** :

```python
@dataclass
class VaultScore:
    vault_id: str

    # Scores individuels (0-100)
    yield_score: float         # Rendement ajusté à la volatilité
    stability_score: float     # Régularité du yield dans le temps
    risk_score: float          # Risque protocole/smart contract/TVL
    momentum_score: float      # Tendance du yield (monte vs descend)
    liquidity_score: float     # Capacité à entrer/sortir sans slippage
    prediction_score: float    # Score prédictif (ML DefiLlama + notre modèle)

    # Score composite
    composite_score: float     # Pondéré selon le risk profile

    # Metadata
    computed_at: datetime
```

**Calcul détaillé** :

#### Yield Score (0-100)
```
yield_raw = apy_total
yield_adjusted = apy_total / max(sigma, 0.01)   # Sharpe-like ratio du yield
yield_score = normalize(yield_adjusted, percentile_rank_across_all_vaults)
```

#### Stability Score (0-100)
```
cv = sigma / max(mu, 0.01)                       # Coefficient de variation
trend_consistency = correlation(apy_timeseries, time)  # R² de la tendance
stability_score = (1 - cv) * 50 + trend_consistency * 50
```

#### Risk Score (0-100, plus haut = plus sûr)
```
protocol_age_score    = min(protocol_age_days / 365, 1.0) * 20
tvl_score             = min(tvl_usd / 100_000_000, 1.0) * 20    # Cap at $100M
audit_score           = 20 if audited else 0
il_score              = 20 if il_risk == "no" else 5
diversification_score = 20 if exposure == "single" else 10
risk_score            = sum(above)
```

#### Momentum Score (0-100)
```
short_momentum  = apy_trend_1d * 0.3          # Tendance court terme
medium_momentum = apy_trend_7d * 0.5          # Tendance moyen terme
long_momentum   = apy_trend_30d * 0.2         # Tendance long terme
momentum_raw    = short_momentum + medium_momentum + long_momentum
momentum_score  = sigmoid_normalize(momentum_raw)
```

#### Liquidity Score (0-100)
```
tvl_ratio       = our_deposit / tvl_usd        # Impact de notre entrée
slippage_est    = estimate_slippage(tvl_ratio)  # Estimation slippage
exit_capacity   = tvl_usd * 0.05               # 5% de TVL = exit safe
liquidity_score = 100 * (1 - slippage_est) * min(exit_capacity / our_deposit, 1.0)
```

#### Prediction Score (0-100)
```
defillama_pred  = prediction_probability if prediction_class in ["Stable/Up"] else (100 - prediction_probability)
tvl_flow_signal = analyze_tvl_inflows()        # TVL qui monte = dilution à venir
incentive_phase = detect_incentive_lifecycle()  # Début, milieu, fin de programme
prediction_score = defillama_pred * 0.4 + tvl_flow_signal * 0.3 + incentive_phase * 0.3
```

#### Composite Score (pondéré par risk profile)
```python
PROFILE_WEIGHTS = {
    "conservative": {
        "yield": 0.15, "stability": 0.30, "risk": 0.30,
        "momentum": 0.05, "liquidity": 0.15, "prediction": 0.05
    },
    "balanced": {
        "yield": 0.25, "stability": 0.20, "risk": 0.20,
        "momentum": 0.10, "liquidity": 0.10, "prediction": 0.15
    },
    "aggressive": {
        "yield": 0.30, "stability": 0.10, "risk": 0.10,
        "momentum": 0.15, "liquidity": 0.05, "prediction": 0.30
    },
    "degen": {
        "yield": 0.20, "stability": 0.00, "risk": 0.00,
        "momentum": 0.25, "liquidity": 0.05, "prediction": 0.50
    }
}
```

---

### 3.3 Prediction Engine (L'avantage compétitif)

**Responsabilité** : Anticiper les mouvements de yield pour être early.

#### 3.3.1 Quantitative Predictions

**APY Mean-Reversion Model** :
Les yields DeFi sont mean-reverting — un APY qui spike tend à revenir à sa moyenne. On modélise ça avec un processus d'Ornstein-Uhlenbeck :

```
dY = θ(μ - Y)dt + σdW

Y = APY actuel
μ = APY moyen long terme (mu de DefiLlama)
θ = vitesse de retour à la moyenne (calibré par vault)
σ = volatilité (sigma de DefiLlama)
```

**Usage** : Si un vault a un APY très au-dessus de sa moyenne, il va probablement baisser. Si l'APY est en dessous, il va remonter. On time nos entrées/sorties.

**TVL-APY Relationship Model** :
```
APY_estimated = f(TVL) — relation inverse typiquement hyperbolique
Si TVL augmente de X% → APY baisse d'environ Y%
```

On monitore les inflows TVL en temps réel. Si un vault commence à attirer du capital rapidement, on prédit la dilution du yield et on sort AVANT les autres.

**Regime Detection (adapté du crypto_bot)** :
- **High Yield Regime** : APY médian du marché > percentile 75 → marché généreux, diversifier
- **Low Yield Regime** : APY médian < percentile 25 → être très sélectif, concentrer
- **Volatile Regime** : Sigma moyen élevé → réduire les positions, favoriser les stablecoins
- **Incentive Boom** : Nombre de vaults avec apyReward > apyBase en hausse → chasser les incentives

#### 3.3.2 Qualitative Predictions (Claude AI)

C'est ici que Claude comme moteur d'analyse devient un vrai avantage.

**Governance Proposal Analysis** :
```
Toutes les 6h :
1. Scraper les governance forums (Snapshot, Tally, forum posts)
   des top 50 protocols surveillés
2. Envoyer à Claude : "Analyse cette proposal. Impact sur les yields ?
   Quels vaults seront affectés ? Timeline ?"
3. Claude retourne un signal structuré :
   {
     protocol: "aave",
     impact: "positive",
     affected_vaults: ["aave-v3-usdc-ethereum"],
     magnitude: "medium",
     timeline: "2-4 weeks",
     reasoning: "Proposal to increase USDC supply cap + new merit rewards"
   }
```

**Incentive Program Detection** :
```
Toutes les 4h :
1. Monitorer les annonces de programmes d'incentives
   (X/Twitter feeds des protocols, blogs, Discord announcements)
2. Détecter les patterns :
   - Nouveau programme annoncé → SIGNAL: enter early
   - Programme en milieu de cycle → SIGNAL: hold si APY stable
   - Fin de programme annoncée → SIGNAL: plan exit
   - Renouvellement voté → SIGNAL: stay
3. Claude analyse et structure ces signaux
```

**TVL Flow Intelligence** :
```
Toutes les heures :
1. Détecter les whale movements (gros dépôts/retraits)
   via les events on-chain
2. Analyser le sentiment :
   - Whale deposit = confidence → potentiellement suivre
   - Whale withdrawal = early warning → évaluer la sortie
   - Smart money tracking (adresses connues de fonds/DAOs)
```

**Signal Fusion** :
```python
class PredictionSignal:
    source: str               # "quantitative", "governance", "incentive", "tvl_flow"
    vault_id: str
    direction: str            # "bullish", "bearish", "neutral"
    confidence: float         # 0.0 - 1.0
    magnitude: str            # "low", "medium", "high"
    timeline: str             # "hours", "days", "weeks"
    reasoning: str            # Explication (pour le dashboard)
    expires_at: datetime      # Quand le signal n'est plus valide
```

Tous les signaux sont agrégés par vault avec un weighted consensus :
```
final_prediction = Σ(signal.confidence * signal.weight * direction_multiplier)
```

Poids par source : quantitative (0.4), incentive (0.25), governance (0.2), tvl_flow (0.15)

---

### 3.4 Allocation Engine

**Responsabilité** : Déterminer le portfolio optimal de vaults.

#### Approche : Modified Mean-Variance Optimization

Contrairement à ZyFAI (100% sur 1 vault), on optimise un portefeuille.

**Fonction objectif** :
```
Maximiser : Σ(wi * expected_yield_i) - λ * portfolio_risk

Sous contraintes :
- Σ(wi) = 1                           # Fully invested
- 0 <= wi <= max_allocation            # Max par vault (profil-dépendant)
- wi = 0 si risk_score_i < min_risk    # Floor de risque
- Σ(wi pour chain_j) <= max_chain_pct  # Diversification cross-chain
- Σ(wi pour protocol_j) <= max_proto   # Diversification cross-protocol
- n_vaults >= min_vaults               # Nombre min de vaults
- n_vaults <= max_vaults               # Nombre max de vaults
```

**Paramètres par profil** :

| Paramètre | Conservative | Balanced | Aggressive | Degen |
|-----------|-------------|----------|------------|-------|
| `λ` (risk aversion) | 2.0 | 1.0 | 0.3 | 0.05 |
| `max_allocation` par vault | 40% | 50% | 70% | 25% |
| `max_chain_pct` | 50% | 60% | 80% | 100% |
| `max_protocol_pct` | 40% | 50% | 70% | 40% |
| `min_vaults` | 4 | 3 | 1 | 5 |
| `max_vaults` | 8 | 6 | 5 | 15 |
| `min_tvl` | $10M | $2M | $500k | $50k |
| `min_risk_score` | 60 | 40 | 20 | 0 |
| `stablecoin_min_pct` | 50% | 20% | 0% | 0% |
| `yield_stacking` autorisé | Non | Partiel | Oui | Oui (multi-level) |
| `cross_chain` autorisé | Non | Oui | Oui | Oui |
| APY cible indicatif | 5-10% | 10-20% | 20%+ | 50-500%+ |

**Expected Yield** (ajusté par les prédictions) :
```
expected_yield_i = apy_current_i * decay_factor
                 + prediction_adjustment_i
                 - estimated_fees_i (gas, slippage, bridge)
```

Le `decay_factor` intègre la mean-reversion : un APY anormalement haut est pondéré à la baisse.

**Rebalancing Decision** :
```python
def should_rebalance(current_allocation, optimal_allocation):
    """Décide si un rebalancing vaut le coût."""

    # Calculer le gain attendu du rebalancing
    expected_gain = compute_expected_yield_delta(
        current_allocation, optimal_allocation, horizon=7  # 7 jours
    )

    # Calculer le coût total du rebalancing
    total_cost = sum(
        estimate_withdrawal_cost(vault_from, amount) +
        estimate_bridge_cost(chain_from, chain_to, amount) +
        estimate_deposit_cost(vault_to, amount)
        for vault_from, vault_to, amount in rebalance_ops
    )

    # Ajouter le coût d'opportunité (temps hors-marché)
    opportunity_cost = estimate_time_out_of_market(rebalance_ops) * current_avg_apy

    # Seuil dynamique : le gain doit justifier le coût avec marge
    min_gain_multiplier = 2.0  # Le gain doit être 2x le coût
    return expected_gain > (total_cost + opportunity_cost) * min_gain_multiplier
```

---

### 3.5 Execution Engine

**Responsabilité** : Exécuter les transactions on-chain de manière sûre et optimisée.

#### Architecture d'exécution

```
User's Wallet (MetaMask / WalletConnect)
          │
          │ Sign transactions
          ▼
┌─────────────────────────┐
│   Transaction Builder   │
│                         │
│  1. Approval check      │  ← Vérifie les allowances ERC-20
│  2. Slippage check      │  ← Simule via tenderly/local fork
│  3. Gas optimization    │  ← Attend les périodes de gas bas
│  4. Batch if possible   │  ← Multicall pour grouper les txs
│  5. Build & sign        │  ← Prépare la transaction
│  6. Submit & monitor    │  ← Soumet et track la confirmation
└─────────────────────────┘
          │
          ▼
┌─────────────────────────────────────────────────┐
│              EXECUTION STRATEGIES                │
│                                                   │
│  ┌───────────┐  ┌──────────┐  ┌──────────────┐  │
│  │ ERC-4626  │  │ Protocol │  │ Bridge + Swap│  │
│  │ Standard  │  │ Specific │  │ (Li.Fi/1inch)│  │
│  │ deposit() │  │ ABIs     │  │              │  │
│  │ withdraw()│  │          │  │              │  │
│  └───────────┘  └──────────┘  └──────────────┘  │
└─────────────────────────────────────────────────┘
```

#### Vault Interaction Flow

**Deposit** :
```
1. Check : vault pas en pause, pas de lock, capacity OK
2. Approve : Si allowance insuffisante → tx approve (ou permit2)
3. Preview : vault.previewDeposit(amount) → shares attendues
4. Simulate : Dry-run via eth_call pour vérifier le résultat
5. Execute : vault.deposit(amount, receiver)
6. Verify : Vérifier balance de shares reçues = preview ± 0.1%
7. Record : Sauvegarder la position dans la DB
```

**Withdraw** :
```
1. Check : pas de lock actif, shares suffisantes
2. Preview : vault.previewRedeem(shares) → assets attendus
3. Simulate : Dry-run
4. Execute : vault.redeem(shares, receiver, owner)
5. Verify : Balance d'assets reçus
6. Record : Mettre à jour la DB, calculer P&L réalisé
```

**Cross-chain Move** :
```
1. Withdraw du vault source (chain A)
2. Bridge via Li.Fi/Socket API :
   - Quote : GET /v1/quote avec fromChain, toChain, fromToken, toToken, amount
   - Vérifie slippage < max autorisé
   - Execute : signe la tx de bridge
3. Attendre confirmation cross-chain (polling ou webhook)
4. Deposit dans le vault destination (chain B)
```

#### Sécurité

- **Simulation obligatoire** : Chaque tx est simulée avant exécution
- **Slippage max** : Configurable (default 0.5% pour stables, 1% pour volatile)
- **Approval amounts** : Exact (pas infinite approve)
- **Timelock** : Délai configurable entre la décision et l'exécution (default 0 pour auto, configurable pour review humaine)
- **Emergency stop** : Kill switch qui retire tout vers le wallet source
- **Whitelist** : Seuls les vaults/protocols whitelistés peuvent recevoir des fonds

---

### 3.6 Risk Manager

**Responsabilité** : Protéger le capital en toutes circonstances.

#### Règles absolues (non-overridable)

```python
# Jamais dépassés, quel que soit le profil
MAX_SINGLE_VAULT_PCT = 0.70        # Max 70% dans un seul vault
MAX_SINGLE_CHAIN_PCT = 0.80        # Max 80% sur une seule chain
MAX_SINGLE_PROTOCOL_PCT = 0.70     # Max 70% sur un seul protocol
MIN_TVL_ABSOLUTE = 100_000         # $100k minimum TVL
MAX_DAILY_REBALANCE_OPS = 10       # Max 10 rebalances par jour
MAX_GAS_SPEND_DAILY_PCT = 0.02     # Max 2% du portfolio en gas/jour
EMERGENCY_TVL_DROP_PCT = 0.30      # Exit si TVL drop > 30% en 1h
EMERGENCY_APY_DROP_FACTOR = 0.5    # Exit si APY drop > 50% soudainement
```

#### Monitoring continu

```python
async def risk_check_loop():  # Toutes les 5 minutes
    for position in active_positions:
        vault = get_vault_data(position.vault_id)

        # 1. TVL crash detection
        if vault.tvl_change_1h < -EMERGENCY_TVL_DROP_PCT:
            trigger_emergency_exit(position, reason="TVL crash")

        # 2. APY collapse detection
        if vault.apy_total < position.entry_apy * EMERGENCY_APY_DROP_FACTOR:
            flag_for_rebalance(position, priority="high")

        # 3. Smart contract risk (exploit detection)
        if detect_unusual_activity(vault):  # Gros withdraws, events anormaux
            trigger_emergency_exit(position, reason="Anomaly detected")

        # 4. Depeg detection (pour stablecoins)
        if position.is_stablecoin and get_peg_deviation(vault) > 0.02:
            trigger_emergency_exit(position, reason="Depeg risk")

        # 5. Health factor monitoring (pour yield stacking)
        if position.has_borrow:
            if position.health_factor < 1.3:
                trigger_deleverage(position)
```

---

### 3.7 Yield Stacking Module (Aggressive uniquement)

**Responsabilité** : Composer les rendements via recursive lending.

```
Étape 1: Deposit 1000 USDC dans Morpho vault
         → Reçoit 1000 mUSDC (receipt token)
         → Earn: 8% APY

Étape 2: Utilise mUSDC comme collateral sur Aave
         → Emprunte 700 USDC (LTV 70%)
         → Coût: 5% APY borrow

Étape 3: Re-deposit 700 USDC dans Morpho vault
         → Earn: 8% APY sur 700 USDC supplémentaires

Rendement net sur 1000 USDC:
  Earn: 1700 * 8% = 136 USDC/an
  Cost: 700 * 5% = 35 USDC/an
  Net: 101 USDC/an = 10.1% APY (vs 8% sans stacking)

Risques contrôlés:
  - Health factor initial: 1000/700 = 1.43
  - Auto-deleverage si HF < 1.3
  - Max 1 niveau de recursion en V1 (pas de boucle infinie)
```

**Contraintes** :
- Seulement si spread (earn - borrow) > 2%
- Max 1 niveau de recursion en V1
- Health factor minimum : 1.3 (conservative), 1.2 (aggressive)
- Auto-deleverage immédiat si HF descend sous le seuil

---

### 3.8 Degen Mode — Profil "Je suis cramé"

**Philosophie** : Chasser les rendements extrêmes (+100% à +1000% APY) tout en survivant.
Ces vaults existent réellement — nouveaux protocoles, programmes d'incentives agressifs, launch
boosters, points farming pré-airdrop. Le problème : 90% sont des pièges (rug pulls, rendements
éphémères, smart contracts non audités). Le Degen Mode joue ce jeu mais avec un filet.

#### La stratégie "Buckshot" : beaucoup de petites balles, pas un gros tir

```
Principe fondamental :
  Si 1 vault sur 10 fait x10 et les 9 autres font -50%,
  le résultat net est POSITIF.

  Mise de départ : $1000 répartis sur 10 vaults à $100 chacun
  Scénario réaliste :
    - 2 vaults rug/effondrent      → 2 × $0    = $0
    - 3 vaults APY s'effondre      → 3 × $30   = $90
    - 3 vaults OK mais pas ouf     → 3 × $120  = $360
    - 1 vault très bon             → 1 × $300  = $300
    - 1 vault moonshot             → 1 × $800  = $800
    Total: $1,550 sur $1,000 investi = +55%

  Clé : la DIVERSIFICATION sur des micro-positions
  permet de capturer les outliers sans mourir.
```

#### Vault Discovery pour Degen Mode

```python
class DegenVaultScanner:
    """
    Scanne spécifiquement les vaults à haut rendement
    avec des filtres anti-rug adaptés.
    """

    # Critères de découverte
    MIN_APY = 100.0              # Seulement les vaults > 100% APY
    MAX_AGE_DAYS = 30            # Nouveaux vaults (< 30 jours)
    MIN_TVL = 50_000             # Au moins $50k (pas un vault fantôme)
    MAX_TVL = 10_000_000         # Pas trop gros (le rendement a déjà été dilué)

    # Filtres anti-rug (couche 1 : automatique)
    RUG_FILTERS = {
        "min_unique_depositors": 20,       # Pas un vault avec 3 wallets
        "contract_verified": True,          # Code source vérifié sur explorer
        "protocol_age_min_days": 7,         # Protocol existe depuis > 7 jours
        "has_social_presence": True,        # Twitter/Discord actifs
        "no_mint_function": True,           # Pas de mint infini sur le token reward
        "liquidity_locked_or_sufficient": True,  # Exit liquidity existe
    }

    # Scoring spécifique degen (couche 2 : qualitatif)
    DEGEN_SCORE_FACTORS = {
        "team_doxxed": 15,                  # Équipe connue
        "audited": 20,                      # Audit (même partiel)
        "fork_of_known_protocol": 15,       # Fork d'Aave/Compound = plus sûr
        "backed_by_known_fund": 15,         # VC connu impliqué
        "organic_tvl_growth": 10,           # TVL croît naturellement (pas un spike)
        "incentive_source_clear": 15,       # On sait d'où vient le rendement
        "token_utility_beyond_farming": 10, # Le token sert à quelque chose
    }
```

#### Allocation Degen

```python
DEGEN_ALLOCATION = {
    # Portfolio split : le cœur reste protégé
    "core_safe_pct": 0.40,        # 40% dans des vaults "sûrs" (Aave, Morpho, Yearn)
                                   # → Filet de sécurité, ne peut pas tout perdre
    "degen_bucket_pct": 0.60,     # 60% dans le bucket degen

    # Le bucket degen est fragmenté
    "degen_rules": {
        "max_per_vault_pct": 0.08,      # Max 8% du total par vault degen
                                         # → Sur $1000, max $80 par vault
        "min_vaults_degen": 5,           # Au moins 5 positions degen
        "max_vaults_degen": 15,          # Pas plus de 15 (ingérable sinon)
        "rebalance_frequency": "4h",     # Check toutes les 4h (ça bouge vite)
    },

    # Règles de sortie agressives
    "exit_rules": {
        "take_profit_2x": 0.50,          # À +100%, retirer 50% (sécuriser le capital)
        "take_profit_5x": 0.75,          # À +400%, retirer 75% (laisser courir 25%)
        "stop_loss_pct": 0.40,           # Stop loss à -40% (couper les pertes)
        "apy_collapse_exit": 0.30,       # Si APY drop > 70%, exit immédiat
        "tvl_exodus_exit": 0.50,         # Si TVL drop > 50% en 24h, exit immédiat
        "max_hold_days": 14,             # Pas de position > 14 jours
                                          # (les incentives sont éphémères)
    }
}
```

#### Intelligence Degen (Claude-powered)

```
Toutes les 4h, Claude analyse les vaults degen candidats :

PROMPT:
"Tu es un analyste DeFi spécialisé dans la détection de risques.
Analyse ce vault :
- Protocol: {name}, Chain: {chain}, APY: {apy}%, TVL: ${tvl}
- Contract: {address} (verified: {verified})
- Token reward: {token} (market cap: ${mcap}, liquidity: ${liq})
- Protocol age: {age} days, Depositors: {depositors}
- Source du yield: {yield_source}
- Équipe: {team_info}
- Audit: {audit_status}

Questions :
1. D'où vient RÉELLEMENT le rendement ? Est-ce soutenable ?
2. Red flags détectés ? (tokenomics, team, smart contract patterns)
3. Score de confiance 0-100 pour un placement de 14 jours max.
4. Scénario de sortie si ça tourne mal : liquidité suffisante ?
5. Verdict : ENTER / SKIP / WATCH"
```

**Signaux spécifiques degen** :
- **Nouveau protocol launch** : Les premiers jours ont les meilleurs APY → entrer dans les 48h
- **Points/Airdrop farming** : Pré-airdrop = rendement implicite massif → tracker les annonces
- **Incentive epoch reset** : Début de nouvelle epoch = APY boost → timer l'entrée
- **Whale exit detected** : Gros wallet qui sort → sortir aussi (fast follow)
- **Token unlock imminent** : Dump probable → sortir avant

#### Dashboard Degen

```
┌──────────────────────────────────────────────────────────────┐
│  DEGEN MODE                                    Portfolio: $1,247 │
│  Core Safe: $498 (39.9%)  │  Degen Bucket: $749 (60.1%)        │
│  Degen P&L: +$149 (+24.8%)  │  Active Hunts: 12                │
├──────────────────────────────────────────────────────────────┤
│                                                                │
│  DEGEN POSITIONS (sorted by P&L):                              │
│  ┌────────────────────────────────────────────────────────┐   │
│  │ SonicSwap USDC    │ Sonic  │ 847% │ +$156 │ 3d  │ TP1 │   │
│  │ HyperLend ETH     │ Hyper  │ 234% │ +$42  │ 5d  │ RUN │   │
│  │ NewDEX Points     │ Base   │ ???  │ +$18  │ 8d  │ RUN │   │
│  │ FreshFi USDT      │ ARB    │ 412% │ -$12  │ 2d  │ MON │   │
│  │ YieldBomb DAI     │ ETH    │ 67%  │ -$28  │ 11d │ EXIT│   │
│  │ [RUGGED] FastYield│ BSC    │ 0%   │ -$62  │ 6d  │ RUG │   │
│  └────────────────────────────────────────────────────────┘   │
│                                                                │
│  STATUS LEGEND: TP1=took profit 1, RUN=riding, MON=monitoring  │
│                 EXIT=exiting, RUG=lost (written off)           │
│                                                                │
│  AI DEGEN ALERTS:                                              │
│  🔥 "New protocol MegaYield launching on Base in 6h.           │
│      Fork of Morpho, team doxxed, seed by a16z.                │
│      Early depositor APY estimated 500%+ for 48h.              │
│      Confidence: 72/100. Recommend: ENTER with $80 max."       │
│                                                                │
│  ⚠️ "FreshFi token unlock in 36h (15% of supply).              │
│      Historical pattern: -40% dump post-unlock.                 │
│      Recommend: EXIT within 24h."                               │
│                                                                │
│  DEGEN STATS (lifetime):                                       │
│  Vaults entered: 47 │ Profitable: 28 (60%)                    │
│  Avg gain (winners): +142% │ Avg loss (losers): -38%           │
│  Best: +1,240% (MoonVault) │ Worst: -100% (rug)               │
│  Total degen P&L: +$2,847 on $3,200 deployed                  │
└──────────────────────────────────────────────────────────────┘
```

#### Pourquoi ça marche mathématiquement

```
Modèle de Kelly adapté au degen :

Hypothèses conservatrices :
  p (win rate) = 0.55         # 55% des vaults degen sont rentables
  b (avg win / avg loss) = 3.0 # Les winners font 3x les losers

  Kelly optimal = p - (1-p)/b = 0.55 - 0.45/3 = 0.40

  → On devrait allouer ~40% au bucket degen
  → On met 60% car on diversifie en 10+ positions
    (le Kelly s'applique à chaque micro-position)

  Expected value par position degen :
  EV = p * avg_win - (1-p) * avg_loss
  EV = 0.55 * 1.42 - 0.45 * 0.38
  EV = 0.781 - 0.171 = +0.61 par dollar investi

  → Chaque dollar degen a une EV de +$0.61
  → Avec 10 positions, la variance baisse et l'EV converge
```

---

## 4. Stack Technique

### Backend
- **Python 3.12+** avec **FastAPI** (async, performant)
- **SQLAlchemy** + **PostgreSQL** (données relationnelles)
- **TimescaleDB** (extension PG pour timeseries APY/TVL)
- **Redis** (cache, rate limiting, pub/sub pour events)
- **Celery** ou **APScheduler** (tâches périodiques : collect, analyze, rebalance)
- **web3.py** (interactions blockchain)
- **httpx** (HTTP client async pour les APIs)

### Frontend
- **Next.js 14+** (React, SSR, App Router)
- **wagmi** + **viem** (wallet connect, interactions Web3)
- **WalletConnect** / **RainbowKit** (multi-wallet support)
- **TailwindCSS** + **shadcn/ui** (UI components)
- **Recharts** ou **Lightweight Charts** (graphiques APY/performance)

### Infrastructure
- **Docker Compose** (dev local)
- Deploiement : Railway / Fly.io / VPS (backend) + Vercel (frontend)

### AI
- **Claude API** (Anthropic SDK) pour :
  - Analyse de governance proposals
  - Interprétation de signaux qualitatifs
  - Résumé d'activité pour l'utilisateur
  - Détection d'anomalies dans les patterns

---

## 5. UX Flow

### Onboarding (< 2 minutes)

```
1. Landing page → "Start Earning"
2. Connect Wallet (MetaMask, WalletConnect, Coinbase Wallet)
3. Sélection du profil de risque :
   ┌──────────────────────────────────────────────────────────────────┐
   │  Conservative    Balanced       Aggressive      Degen            │
   │  5-10% APY       10-20% APY     20%+ APY        50-500%+ APY   │
   │  Stablecoins     Mixed          All assets      High-risk hunts │
   │  Low risk        Medium risk    Higher risk     "Je suis cramé" │
   │  4-8 vaults      3-6 vaults     1-5 vaults      5-15 micro-pos │
   │                                                  40% safe core  │
   └──────────────────────────────────────────────────────────────────┘
4. Choisir le montant à déployer
5. Choisir les chains autorisées (toggle par chain)
6. Review allocation proposée → Approve
7. Signer les transactions → Funds deployed
```

### Dashboard

```
┌──────────────────────────────────────────────────────┐
│  Portfolio Value: $10,432.18  (+$432.18 / +4.32%)    │
│  Current APY: 12.8%  │  Since: 32 days               │
│  Profile: Balanced    │  Vaults: 4                    │
├──────────────────────────────────────────────────────┤
│                                                        │
│  📈 Performance Chart (line: portfolio value over time) │
│                                                        │
├──────────────────────────────────────────────────────┤
│  Active Positions:                                     │
│  ┌────────────────────────────────────────────────┐   │
│  │ Morpho USDC (Ethereum)  │ 35% │ 14.2% │ +$180 │   │
│  │ Aave USDC (Arbitrum)    │ 28% │ 11.8% │ +$132 │   │
│  │ Yearn DAI (Base)        │ 22% │ 10.5% │ +$89  │   │
│  │ Beefy USDT (Sonic)      │ 15% │ 18.1% │ +$31  │   │
│  └────────────────────────────────────────────────┘   │
├──────────────────────────────────────────────────────┤
│  Recent Activity:                                      │
│  • 2h ago: Rebalanced 15% from Aave→Morpho (+2.4% APY)│
│  • 1d ago: New vault discovered: Beefy USDT on Sonic   │
│  • 3d ago: Exited Compound (APY dropped below threshold)│
├──────────────────────────────────────────────────────┤
│  AI Insights:                                          │
│  "Aave governance proposing increased USDC incentives  │
│   next epoch. Monitoring for early entry opportunity."  │
└──────────────────────────────────────────────────────┘
```

---

## 6. Phases de Développement

### Phase 1 — Foundation (MVP)
**Objectif** : Data collection + scoring + dashboard read-only

- [ ] Projet setup (monorepo, Docker, CI)
- [ ] Data Collector : DefiLlama + Beefy intégration
- [ ] Database schema + timeseries storage
- [ ] Scoring Engine (6 dimensions)
- [ ] API REST (FastAPI) : list vaults, scores, top opportunities
- [ ] Frontend : Connect wallet, risk profile, vault explorer
- [ ] Dashboard : affichage des top vaults avec scores

**Résultat** : Un "moteur de recherche" intelligent de vaults, scoré et classé.

### Phase 2 — Execution
**Objectif** : Deposit/withdraw automatisé dans les vaults

- [ ] Execution Engine : ERC-4626 deposit/withdraw
- [ ] Transaction builder + simulation
- [ ] Allocation Engine (Mean-Variance optimizer)
- [ ] Rebalancing automatique (seuils dynamiques)
- [ ] Risk Manager : monitoring continu, emergency exits
- [ ] Position tracking + P&L réel
- [ ] Frontend : allocation view, approve rebalances, activity feed

**Résultat** : Bot fonctionnel qui deploy et rebalance les fonds.

### Phase 3 — Intelligence
**Objectif** : Prédictions et avantage compétitif

- [ ] Prediction Engine : modèle quantitatif (mean-reversion, TVL-APY)
- [ ] Claude AI integration : governance analysis, incentive detection
- [ ] On-chain event monitoring (whale tracking, TVL flows)
- [ ] Signal fusion et adjustment des allocations
- [ ] Frontend : AI insights panel, prediction confidence display

**Résultat** : Le bot anticipe les mouvements au lieu de les suivre.

### Phase 4 — Advanced
**Objectif** : Yield stacking + cross-chain

- [ ] Cross-chain execution via Li.Fi/Socket
- [ ] Yield stacking module (recursive lending)
- [ ] Health factor monitoring automatique
- [ ] Protocol-specific adapters (non-4626 vaults)
- [ ] Advanced risk scoring (on-chain audit verification)

**Résultat** : Rendement maximisé avec strategies composées.

### Phase 5 — Scale
**Objectif** : Production-ready, multi-users

- [ ] Account abstraction (optional: Smart Account pour gas sponsoring)
- [ ] Multi-user support
- [ ] Notification system (Telegram, email)
- [ ] Tax reporting / P&L export
- [ ] Mobile-responsive dashboard
- [ ] Performance analytics avancées

---

## 7. Métriques de Succès

| Métrique | Target Phase 1 | Target Phase 3 | Target Phase 5 |
|----------|----------------|----------------|----------------|
| Vaults indexés | 5,000+ | 15,000+ | 19,000+ |
| Chains supportées | 3 (ETH, ARB, Base) | 6+ | 15+ |
| Latence data | < 30 min | < 15 min | < 5 min |
| APY surperformance vs hold | N/A | +2-3% vs passif | +5%+ vs passif |
| Temps entre décision et exécution | N/A | < 5 min | < 1 min |
| Uptime monitoring | 95% | 99% | 99.9% |
| Prédictions correctes (direction) | N/A | > 60% | > 70% |

---

## 8. Risques et Mitigations

| Risque | Impact | Mitigation |
|--------|--------|------------|
| Smart contract exploit sur un vault | Perte partielle de fonds | Diversification + TVL monitoring + emergency exit |
| Depeg d'un stablecoin | Perte de valeur | Monitoring de peg, exit rapide si déviation > 2% |
| Gas spike pendant rebalance | Coût élevé | Gas estimation pré-tx, report si gas > seuil |
| API DefiLlama down | Pas de data | Fallback sur Beefy/Yearn, cache Redis de 1h |
| Bridge exploit | Perte des fonds bridgés | Utiliser seulement des bridges battle-tested, limiter les montants |
| Regulatory risk | Service shutdown | Self-hosted option, non-custodial architecture |
| Front-running des rebalances | Slippage accru | Private mempools (Flashbots), petites transactions |
| Yield farming death spiral | APY collapse | Prediction engine + limites de concentration |
