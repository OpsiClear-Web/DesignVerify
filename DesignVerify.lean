import Std
import Lean.Data.Json
import Lean.Elab.Command
import Lean.Util.CollectAxioms

/-! Exact models of the design rulebook. Observations and approval decisions are inputs. -/

namespace DesignVerify

inductive Level where
  | must | should
  deriving DecidableEq

inductive Evidence where
  | missing | invalid | passed | failed
  deriving DecidableEq

inductive Selection where
  | active | conditional | outside
  deriving DecidableEq

inductive Scope where
  | universal
  | platform (name : String)
  | style (name : String)
  deriving DecidableEq

-- Brief selection is not evidence and does not waive release review.
def selectScope (scope : Scope) (platform : String) (style : Option String) : Selection :=
  match scope with
  | .universal => .active
  | .platform name => if platform = name then .active else .outside
  | .style name =>
    match style with
    | none => .conditional
    | some actual => if actual = name then .active else .outside

theorem universal_active (platform : String) (style : Option String) :
    selectScope .universal platform style = .active := rfl

theorem style_change_only (scope : Scope) (platform : String) (before after : Option String)
    (changed : selectScope scope platform before ≠ selectScope scope platform after) :
    ∃ name, scope = .style name := by
  cases scope with
  | universal => exact (changed rfl).elim
  | platform _ => exact (changed rfl).elim
  | style name => exact ⟨name, rfl⟩

def blocksBrief (level : Level) (issue : Bool) : Bool :=
  match level with
  | .must => issue
  | .should => false

theorem brief_blockers (checks : List (Level × Bool)) :
    checks.any (fun (level, issue) => blocksBrief level issue) = true ↔
      (Level.must, true) ∈ checks := by
  constructor
  · intro h
    obtain ⟨⟨level, issue⟩, member, blocks⟩ := List.any_eq_true.mp h
    cases level <;> cases issue <;> first | exact member | cases blocks
  · intro member
    exact List.any_eq_true.mpr ⟨(Level.must, true), member, rfl⟩

-- Inputs are classified evidence and an approved exception, not proofs of human perception.
def sufficient (level : Level) (evidence : Evidence) (excepted : Bool) : Bool :=
  match evidence with
  | .missing | .invalid => false
  | .passed => true
  | .failed => if level = .should then excepted else false

theorem missing_blocks (level : Level) (excepted : Bool) :
    sufficient level .missing excepted = false ∧ sufficient level .invalid excepted = false :=
  ⟨rfl, rfl⟩

theorem must_pass (evidence : Evidence) (excepted : Bool) :
    sufficient .must evidence excepted = true ↔ evidence = .passed := by
  cases evidence <;> cases excepted <;> decide

theorem should_pass (evidence : Evidence) (excepted : Bool) :
    sufficient .should evidence excepted = true ↔
      evidence = .passed ∨ (evidence = .failed ∧ excepted = true) := by
  cases evidence <;> cases excepted <;> decide

-- The caller supplies all applicable findings. Membership imposes no priority or order.
theorem mandatory_pass (findings : List (Level × Evidence × Bool))
    (accepted : findings.all (fun (l, e, x) => sufficient l e x) = true)
    (evidence : Evidence) (excepted : Bool)
    (included : (Level.must, evidence, excepted) ∈ findings) : evidence = .passed :=
  (must_pass evidence excepted).mp
    (List.all_eq_true.mp accepted (Level.must, evidence, excepted) included)

end DesignVerify

namespace DesignVerify

-- Missing trials and inconsistent counts are not measurements of zero.
def share (hits total : Nat) : Option Rat :=
  if 0 < total ∧ hits ≤ total then some ((hits : Rat) / total) else none

theorem share_empty (hits : Nat) : share hits 0 = none := by
  simp [share]

theorem share_excess {hits total : Nat} (h : total < hits) : share hits total = none := by
  simp [share, Nat.not_le_of_lt h]

theorem share_bounds {hits total : Nat} (ht : 0 < total) (hh : hits ≤ total) :
    share hits total = some ((hits : Rat) / total) ∧
    0 ≤ (hits : Rat) / total ∧ (hits : Rat) / total ≤ 1 := by
  have hp : 0 < (total : Rat) := Rat.natCast_pos.mpr ht
  refine ⟨by simp [share, ht, hh], ?_, ?_⟩
  · rw [Rat.div_def]
    exact Rat.mul_nonneg Rat.natCast_nonneg (Rat.le_of_lt (Rat.inv_pos.mpr hp))
  · refine Rat.le_of_mul_le_mul_right ?_ hp
    rw [Rat.div_mul_cancel (Rat.ne_of_lt hp).symm, Rat.one_mul]
    exact Rat.natCast_le_natCast.mpr hh

private theorem gap_sums (gaps : List Rat) (step : Rat) :
    (List.replicate gaps.length step).sum = step * gaps.length ∧
    ((∀ g ∈ gaps, step ≤ g) → step * gaps.length ≤ gaps.sum) := by
  induction gaps with
  | nil => simp
  | cons g gs ih =>
    simp only [List.length_cons, List.replicate_succ, List.sum_cons, ih.1,
      Rat.natCast_add, Rat.natCast_ofNat, Rat.mul_add, Rat.mul_one]
    refine ⟨Rat.add_comm _ _, ?_⟩
    intro h
    have head := h g List.mem_cons_self
    have tail := ih.2 (fun x hx => h x (List.mem_cons_of_mem g hx))
    grind

-- Maximize the smallest gap at fixed length and sum, not perceived balance.
theorem equal_spacing_optimal (gaps : List Rat) (hne : gaps ≠ []) :
    let step := gaps.sum / (gaps.length : Rat)
    let uniform := List.replicate gaps.length step
    (∀ bound : Rat, (∀ g ∈ gaps, bound ≤ g) → bound ≤ step) ∧
    uniform.length = gaps.length ∧ uniform.sum = gaps.sum ∧
    ∀ g ∈ uniform, g = step := by
  intro step uniform
  have hp := Rat.natCast_pos.mpr (List.length_pos_iff.mpr hne)
  have used : step * gaps.length = gaps.sum := Rat.div_mul_cancel (Rat.ne_of_lt hp).symm
  refine ⟨?_, List.length_replicate, (gap_sums gaps step).1.trans used,
    fun _ h => (List.mem_replicate.mp h).2⟩
  intro bound hb
  refine Rat.le_of_mul_le_mul_right ?_ hp
  rw [used]
  exact (gap_sums gaps bound).2 hb

-- For normalized luminances, 20 * min + 1 is positive. Clear the denominator
-- in (max + 1/20) / (min + 1/20) ≥ 9/2 without rounding. This models neither
-- the conversion from sRGB nor an observer's ability to read the result.
def contrastAA (a b : Rat) : Bool :=
  decide (9 * (20 * min a b + 1) ≤ 2 * (20 * max a b + 1))

theorem contrast_product {L : Rat} (lo : 0 ≤ L) :
    (20 * L + 1) * (21 / (20 * L + 1)) = 21 := by
  have hp : 0 < 20 * L + 1 := by grind
  rw [Rat.mul_comm, Rat.div_mul_cancel (Rat.ne_of_lt hp).symm]

theorem contrast_black_or_white {L : Rat} (lo : 0 ≤ L) (hi : L ≤ 1) :
    contrastAA 0 L = true ∨ contrastAA L 1 = true := by
  simp only [contrastAA, decide_eq_true_eq, Rat.min_def, Rat.max_def, if_pos lo, if_pos hi]
  grind

def onGrid (unit num den : Nat) : Bool :=
  decide (0 < unit ∧ 0 < num ∧ 0 < den ∧ den ∣ unit * num)

theorem grid_integral {unit num den : Nat} (hu : 0 < unit) (hn : 0 < num)
    (hd : den ∣ unit) : onGrid unit num den = true := by
  unfold onGrid
  exact decide_eq_true ⟨hu, hn, Nat.pos_of_dvd_of_pos hd hu, Nat.dvd_mul_right_of_dvd hd num⟩

theorem grid_quarters {k num : Nat} (hk : 0 < k) (hn : 0 < num) :
    onGrid (4 * k) num 4 = true :=
  grid_integral (Nat.mul_pos (by decide) hk) hn (Nat.dvd_mul_right 4 k)

end DesignVerify

namespace DesignVerify

-- Keys are flat atomic paths: descend only through records common to all three
-- snapshots. Arrays are atomic. Use α = Option Value for a possibly missing leaf;
-- the outer none means conflict. Parsing and path extraction are not proved here.
section
variable {Key α : Type} [DecidableEq α]

def undoField (before after concurrent : α) : Option α :=
  if before = after then some concurrent
  else if after = concurrent then some before
  else none

def acceptsUndo (before after concurrent restored : Key → α) : Prop :=
  ∀ k, undoField (before k) (after k) (concurrent k) = some (restored k)

-- The unique restoration keeps every remote edit and undoes all other fields.
theorem undo_independent (before after concurrent restored : Key → α)
    (independent : ∀ k, before k ≠ after k → after k = concurrent k) :
    acceptsUndo before after concurrent restored ↔
      restored = fun k => if after k = concurrent k then before k else concurrent k := by
  have field (k : Key) : undoField (before k) (after k) (concurrent k) =
      some (if after k = concurrent k then before k else concurrent k) := by
    by_cases unchanged : before k = after k
    · by_cases remote : after k = concurrent k <;> simp [undoField, unchanged, remote]
    · rw [undoField, if_neg unchanged]
      simp [independent k unchanged]
  constructor
  · intro accepted
    funext k
    exact Option.some.inj ((accepted k).symm.trans (field k))
  · intro h
    rw [h]
    exact field

theorem undo_exact (before after restored : Key → α) :
    acceptsUndo before after after restored ↔ restored = before := by
  rw [undo_independent before after after restored (fun _ _ => rfl)]
  simp

-- Even a remote reversion to the original value conflicts with a local edit.
theorem undo_conflict (before after concurrent restored : Key → α) (k : Key)
    (localEdit : before k ≠ after k) (remoteEdit : after k ≠ concurrent k) :
    ¬ acceptsUndo before after concurrent restored := by
  intro accepted
  have h := accepted k
  simp [undoField, localEdit, remoteEdit] at h

end
end DesignVerify

/-! ## Coverage and compatibility -/

namespace DesignVerify

-- Scan independent streams in canonical ID order. The lower bound advances
-- after each match; no deduplication, sorting or truncating zip in the checker.
private def scanRows {α β : Type} (left : α → Nat) (right : β → Nat)
    (ok : α → β → Bool) (lo : Nat) : List α → List β → Bool
  | [], [] => true
  | a :: as, b :: bs => decide (lo ≤ left a) && left a == right b && ok a b &&
      scanRows left right ok (left a + 1) as bs
  | _, _ => false

private theorem scan_rows_iff {α β : Type} (left : α → Nat) (right : β → Nat)
    (ok : α → β → Bool) (lo : Nat) (as : List α) (bs : List β) :
    scanRows left right ok lo as bs = true ↔ (∀ i ∈ as.map left, lo ≤ i) ∧
      (as.map left).Pairwise (· < ·) ∧ as.map left = bs.map right ∧
      ∀ p ∈ as.zip bs, ok p.1 p.2 = true := by
  induction as generalizing lo bs with
  | nil => cases bs <;> simp [scanRows]
  | cons a as ih =>
    cases bs with
    | nil => simp [scanRows]
    | cons b bs =>
      simp only [scanRows, Bool.and_eq_true, decide_eq_true_eq, beq_iff_eq, ih,
        List.map_cons, List.pairwise_cons, List.cons.injEq, List.zip_cons_cons, List.forall_mem_cons]
      constructor
      · rintro ⟨⟨⟨h, eq⟩, valid⟩, gt, sorted, keys, tail⟩
        exact ⟨⟨h, fun i hi => Nat.le_trans h (Nat.le_of_lt (gt i hi))⟩,
          ⟨gt, sorted⟩, ⟨eq, keys⟩, valid, tail⟩
      · rintro ⟨⟨h, _⟩, ⟨gt, sorted⟩, ⟨eq, keys⟩, valid, tail⟩
        exact ⟨⟨⟨h, eq⟩, valid⟩, gt, sorted, keys, tail⟩

-- Required ordinals come from the catalog; owned includes every decision row.
def partitionOK (required owned : List Nat) : Bool :=
  decide (required ≠ []) && scanRows id id (fun _ _ => true) 0 required owned

theorem partition_exact (required owned : List Nat) :
    partitionOK required owned = true ↔
      required ≠ [] ∧ required.Pairwise (· < ·) ∧ required = owned := by
  simp [partitionOK, scan_rows_iff]

-- Per scope, only the expected side supplies levels and exception approvals.
private def releaseRow (r : Nat × Level × Bool) (o : Nat × Evidence) : Bool :=
  decide (r.2.1 = .must → r.2.2 = false) && sufficient r.2.1 o.2 r.2.2

def covers (expected : List (Nat × Level × Bool)) (observed : List (Nat × Evidence)) : Bool :=
  decide (expected ≠ []) && scanRows Prod.fst Prod.fst releaseRow 0 expected observed

theorem covers_exact (expected : List (Nat × Level × Bool)) (observed : List (Nat × Evidence)) :
    covers expected observed = true ↔ expected ≠ [] ∧
      (expected.map Prod.fst).Pairwise (· < ·) ∧ expected.map Prod.fst = observed.map Prod.fst ∧
      ∀ p ∈ expected.zip observed, (p.1.2.1 = .must → p.1.2.2 = false) ∧
        sufficient p.1.2.1 p.2.2 p.1.2.2 = true := by
  simp [covers, scan_rows_iff, releaseRow]

section
variable {expected : List (Nat × Level × Bool)} {observed : List (Nat × Evidence)}
  {k : Nat} {l : Level} {x : Bool}

theorem covers_sufficient (accepted : covers expected observed = true) (req : (k, l, x) ∈ expected) :
    ∃ e, (k, e) ∈ observed ∧ (l = .must → x = false) ∧ sufficient l e x = true := by
  obtain ⟨_, _, keys, rows⟩ := (covers_exact _ _).mp accepted
  obtain ⟨i, hi⟩ := List.mem_iff_getElem?.mp req
  have aligned := congrArg (fun ids : List Nat => ids[i]?) keys
  cases ho : observed[i]? with
  | none => simp [hi, ho] at aligned
  | some r =>
    have same : k = r.1 := by simpa [hi, ho] using aligned
    have paired : ((k, l, x), r) ∈ expected.zip observed :=
      List.mem_iff_getElem?.mpr ⟨i, List.getElem?_zip_eq_some.mpr ⟨hi, ho⟩⟩
    refine ⟨r.2, ?_, rows _ paired⟩
    rw [same]
    exact List.mem_iff_getElem?.mpr ⟨i, ho⟩

theorem covers_level_policy (accepted : covers expected observed = true) (req : (k, l, x) ∈ expected) :
    match l with
    | .must => x = false ∧ (k, .passed) ∈ observed
    | .should => (k, .passed) ∈ observed ∨ (x = true ∧ (k, .failed) ∈ observed) := by
  obtain ⟨e, member, legal, valid⟩ := covers_sufficient accepted req
  cases l with
  | must =>
    rw [(must_pass e x).mp valid] at member
    exact ⟨legal rfl, member⟩
  | should =>
    rcases (should_pass e x).mp valid with rfl | ⟨rfl, yes⟩
    · exact Or.inl member
    · exact Or.inr ⟨yes, member⟩

theorem covers_valid_observations {e : Evidence} (accepted : covers expected observed = true)
    (reported : (k, e) ∈ observed) : e = .passed ∨ e = .failed := by
  obtain ⟨_, _, keys, rows⟩ := (covers_exact _ _).mp accepted
  have len : observed.length = expected.length := by simpa using congrArg List.length keys.symm
  rw [← List.map_snd_zip (Nat.le_of_eq len)] at reported
  obtain ⟨p, hp, eq⟩ := List.mem_map.mp reported
  have valid := (rows p hp).2
  rw [eq] at valid
  cases e <;> first | exact Or.inl rfl | exact Or.inr rfl | cases valid

theorem covers_all_passed (nonempty : expected ≠ []) (sorted : (expected.map Prod.fst).Pairwise (· < ·))
    (legal : ∀ r ∈ expected, r.2.1 = .must → r.2.2 = false) :
    covers expected (expected.map fun r => (r.1, .passed)) = true := by
  rw [covers_exact]
  refine ⟨nonempty, sorted, by rw [List.map_map]; rfl, ?_⟩
  rw [← List.map_prod_left_eq_zip, List.forall_mem_map]
  exact fun r hr => ⟨legal r hr, rfl⟩

end

example : partitionOK [] [] = false ∧ partitionOK [0, 1, 0] [0, 1, 0] = false := by decide +kernel
-- A waiver cannot change must evidence; the release plan separately forbids it even on a pass.
example : sufficient .must .passed true = true ∧ sufficient .must .failed true = false ∧
    covers [(0, .must, true)] [(0, .passed)] = false := by decide +kernel
example : covers [(0, .should, true)] [(0, .failed)] = true ∧
    covers [(0, .should, false)] [(0, .failed)] = false ∧
    covers [(0, .should, true)] [(0, .missing)] = false ∧
    covers [(0, .should, true)] [(0, .invalid)] = false := by decide +kernel
example :
    let plan : List (Nat × Level × Bool) := [(0, .must, false), (1, .should, true)]
    covers plan [(0, .passed), (1, .failed)] = true ∧
      covers plan [(0, .failed), (1, .failed)] = false ∧
      covers plan [(0, .passed)] = false ∧
      covers plan [(0, .passed), (1, .failed), (2, .passed)] = false := by decide +kernel
example : covers [] [] = false := by decide +kernel
example : covers [(0, .must, false), (0, .should, false)] [(0, .passed), (0, .passed)] = false ∧
    covers [(0, .must, false), (1, .should, false)] [(1, .passed), (0, .passed)] = false ∧
    covers [(0, .must, false)] [(2, .passed)] = false := by decide +kernel

-- Closed component and profile bounds in one shared unit (e.g. CSS px).
def withinBounds (bounds : Rat × Rat) (value : Rat) : Bool :=
  decide (bounds.1 ≤ value ∧ value ≤ bounds.2)

def combineBounds (a b : Rat × Rat) : Rat × Rat := (max a.1 b.1, min a.2 b.2)

def feasibleSize (a b : Rat × Rat) : Option Rat :=
  let both := combineBounds a b
  if both.1 ≤ both.2 then some both.1 else none

theorem bounds_compose (a b : Rat × Rat) (x : Rat) :
    withinBounds (combineBounds a b) x = true ↔ withinBounds a x = true ∧ withinBounds b x = true := by
  simp only [withinBounds, combineBounds, decide_eq_true_eq, Rat.max_def, Rat.min_def]
  grind

theorem profile_refinement {base stronger : Rat × Rat} {x : Rat}
    (lower : base.1 ≤ stronger.1) (upper : stronger.2 ≤ base.2) (ok : withinBounds stronger x = true) :
    withinBounds base x = true := by
  simp only [withinBounds, decide_eq_true_eq] at ok ⊢
  exact ⟨Rat.le_trans lower ok.1, Rat.le_trans ok.2 upper⟩

theorem feasible_size_witness {a b : Rat × Rat} {x : Rat} (chosen : feasibleSize a b = some x) :
    (withinBounds a x = true ∧ withinBounds b x = true) ∧
      ∀ y, (withinBounds a y = true ∧ withinBounds b y = true) → x ≤ y := by
  simp only [← bounds_compose]
  simp only [withinBounds, decide_eq_true_eq]
  simp only [feasibleSize] at chosen
  split at chosen
  · cases chosen
    exact ⟨⟨Rat.le_refl, by assumption⟩, fun _ hy => hy.1⟩
  · cases chosen

theorem feasible_size_conflict (a b : Rat × Rat) :
    feasibleSize a b = none ↔ ¬ ∃ x, withinBounds a x = true ∧ withinBounds b x = true := by
  constructor
  · rintro rejected ⟨x, ha, hb⟩
    have both := (bounds_compose a b x).mpr ⟨ha, hb⟩
    rw [withinBounds, decide_eq_true_eq] at both
    simp [feasibleSize, Rat.le_trans both.1 both.2] at rejected
  · intro conflict
    cases h : feasibleSize a b with
    | none => rfl
    | some x => exact (conflict ⟨x, (feasible_size_witness h).1⟩).elim

example : feasibleSize (1, 3 / 2) (3 / 2, 2) = some (3 / 2) ∧
    feasibleSize (1, 3 / 2) (2, 3) = none := by decide +kernel

end DesignVerify

/-! ## Geometry -/

namespace DesignVerify

-- Exact coordinates on one axis; apply independently to each shared anchor.
theorem alignment_invariant (x y t : Rat) {s : Rat} (positive : 0 < s) :
    x * s + t = y * s + t ↔ x = y := by
  constructor
  · intro aligned
    have h := congrArg (fun z : Rat => z / s) (Rat.add_right_cancel t aligned)
    simpa only [Rat.mul_div_cancel (Rat.ne_of_lt positive).symm] using h
  · intro h; rw [h]

theorem proportion_invariant (w : Rat) {h s : Rat} (height : 0 < h) (scale : 0 < s) :
    w * s / (h * s) = w / h := by
  have recover : w / h * (h * s) = w * s := by
    rw [← Rat.mul_assoc, Rat.div_mul_cancel (Rat.ne_of_lt height).symm]
  rw [← recover, Rat.mul_div_cancel (Rat.ne_of_lt (Rat.mul_pos height scale)).symm]

theorem rhythm_invariant {p : Nat → Rat} {gap : Rat} (regular : ∀ i, p (i+1) = p i + gap)
    (s t : Rat) (i n : Nat) :
    p (i+n) * s + t = p i * s + t + (n : Rat) * (gap * s) := by
  induction n with
  | zero => simp [Rat.add_zero]
  | succ n ih =>
    rw [← Nat.add_assoc, regular, Rat.add_mul,
      Rat.natCast_add, Rat.natCast_ofNat, Rat.add_mul, Rat.one_mul]
    grind

-- Split the parent device-pixel pitch into equal integral pitches, without rounding.
theorem grid_subdivision_integral {unit num den parts : Nat} (base : onGrid unit num den = true)
    (count : 0 < parts) (divides : parts ∣ unit * num / den) :
    onGrid unit num (den * parts) = true ∧ unit * num / (den * parts) * parts = unit * num / den := by
  simp only [onGrid, decide_eq_true_eq] at base ⊢
  obtain ⟨hu, hn, hd, exactPitch⟩ := base
  refine ⟨⟨hu, hn, Nat.mul_pos hd count, Nat.mul_dvd_of_dvd_div exactPitch divides⟩, ?_⟩
  rw [← Nat.div_div_eq_div_mul, Nat.div_mul_cancel divides]

-- Each endpoint can move by δ; a pairwise distance can change by 2δ.
def axisGap (x y : Rat) : Rat := max (x - y) (y - x)

theorem proximity_robust {x y a b x' y' a' b' δ : Rat}
    (margin : axisGap x y + 4 * δ < axisGap a b)
    (hx : x - δ ≤ x' ∧ x' ≤ x + δ) (hy : y - δ ≤ y' ∧ y' ≤ y + δ)
    (ha : a - δ ≤ a' ∧ a' ≤ a + δ) (hb : b - δ ≤ b' ∧ b' ≤ b + δ) :
    axisGap x' y' < axisGap a' b' := by
  simp only [axisGap, Rat.max_def] at margin ⊢
  grind

-- Axis-aligned boxes in the same units. The caller identifies the peer pairs.
def peerOverlap (x y w h a b u v : Rat) : Bool :=
  decide ((0 < w ∧ 0 < u ∧ x < a + u ∧ a < x + w) ∧
          (0 < h ∧ 0 < v ∧ y < b + v ∧ b < y + h))

def insideBox (width height x y w h : Rat) : Bool :=
  decide (0 < w ∧ 0 < h ∧ 0 ≤ x ∧ 0 ≤ y ∧ x + w ≤ width ∧ y + h ≤ height)

private theorem shared_span_iff (x w a u : Rat) :
    (0 < w ∧ 0 < u ∧ x < a + u ∧ a < x + w) ↔
      ∃ l r : Rat, x ≤ l ∧ a ≤ l ∧ l < r ∧ r ≤ x + w ∧ r ≤ a + u := by
  constructor
  · intro bounds
    exact ⟨max x a, min (x + w) (a + u), by grind⟩
  · rintro ⟨l, r, bounds⟩; grind

-- A common subrectangle of positive extent on both axes, not just a shared edge.
theorem peer_overlap_iff (x y w h a b u v : Rat) :
    peerOverlap x y w h a b u v = true ↔
      (∃ l r : Rat, x ≤ l ∧ a ≤ l ∧ l < r ∧ r ≤ x + w ∧ r ≤ a + u) ∧
      (∃ t d : Rat, y ≤ t ∧ b ≤ t ∧ t < d ∧ d ≤ y + h ∧ d ≤ b + v) := by
  simp only [peerOverlap, decide_eq_true_eq, shared_span_iff]

theorem inside_box_iff (width height x y w h : Rat) :
    insideBox width height x y w h = true ↔
      0 < w ∧ 0 < h ∧ ∀ p q : Rat, (x ≤ p ∧ p ≤ x + w ∧ y ≤ q ∧ q ≤ y + h) →
        0 ≤ p ∧ p ≤ width ∧ 0 ≤ q ∧ q ≤ height := by
  simp only [insideBox, decide_eq_true_eq]
  constructor
  · rintro ⟨hw, hh, bounds⟩
    refine ⟨hw, hh, ?_⟩
    intro p q point
    grind
  · rintro ⟨hw, hh, contains⟩
    have lo := contains x y (by grind)
    have hi := contains (x + w) (y + h) (by grind)
    exact ⟨hw, hh, lo.1, lo.2.2.1, hi.2.1, hi.2.2.2⟩

theorem row_placement {width height w h u v gap : Rat}
    (left : 0 < w ∧ 0 < h ∧ h ≤ height) (right : 0 < u ∧ 0 < v ∧ v ≤ height)
    (spacing : 0 ≤ gap) (fits : w + gap + u ≤ width) :
    insideBox width height 0 0 w h = true ∧ insideBox width height (w + gap) 0 u v = true ∧
    peerOverlap 0 0 w h (w + gap) 0 u v = false := by
  simp only [insideBox, peerOverlap, decide_eq_true_eq, decide_eq_false_iff_not]
  grind

private theorem strip_areas_bound {width height w h u v : Rat} (span : w + u ≤ width)
    (hw : 0 ≤ w) (hu : 0 ≤ u) (hh : h ≤ height) (hv : v ≤ height) (hy : 0 ≤ height) :
    w * h + u * v ≤ width * height := by
  have total := Rat.mul_le_mul_of_nonneg_right span hy
  rw [Rat.add_mul] at total
  have left := Rat.mul_le_mul_of_nonneg_left hh hw
  have right := Rat.mul_le_mul_of_nonneg_left hv hu
  grind

-- Areas are in squared coordinate units. Only disjoint interiors can be added directly.
theorem unused_area_conserved {width height x y w h a b u v : Rat}
    (left : insideBox width height x y w h = true) (right : insideBox width height a b u v = true)
    (disjoint : peerOverlap x y w h a b u v = false) :
    let occupied := w * h + u * v
    let unused := width * height - occupied
    0 ≤ unused ∧ occupied + unused = width * height := by
  simp only [insideBox, decide_eq_true_eq] at left right
  simp only [peerOverlap, decide_eq_false_iff_not] at disjoint
  have spans : w + u ≤ width ∨ h + v ≤ height := by grind
  have area : w * h + u * v ≤ width * height := by
    rcases spans with sx | sy
    · apply strip_areas_bound sx <;> grind
    · rw [Rat.mul_comm w h, Rat.mul_comm u v, Rat.mul_comm width height]
      apply strip_areas_bound sy <;> grind
  grind

-- Budget counts equal slots. Retain secondaries in declared priority order, exposing
-- the collapsed suffix separately; zero slots cannot carry even the primary.
def priorityLayout {α : Type} (primary : α) (order : List α) : Nat → Option (List α × List α)
  | 0 => none
  | n + 1 => some (primary :: order.take n, order.drop n)

theorem responsive_priority {α : Type} (primary : α) (order : List α)
    {small large : Nat} (shrinks : small ≤ large) :
    ∃ narrow hidden wide extra : List α,
      priorityLayout primary order (small + 1) = some (narrow, hidden) ∧
      priorityLayout primary order (large + 1) = some (wide, extra) ∧
      narrow.head? = some primary ∧ narrow = wide.take (small + 1) ∧
      narrow.length ≤ small + 1 ∧ narrow ++ hidden = primary :: order := by
  refine ⟨primary :: order.take small, order.drop small, primary :: order.take large,
    order.drop large, rfl, rfl, rfl, ?_, Nat.succ_le_succ (List.length_take_le _ _), ?_⟩
  · rw [List.take_succ_cons, List.take_take, Nat.min_eq_left shrinks]
  · rw [List.cons_append, List.take_append_drop]

example : peerOverlap 0 0 2 2 2 0 3 1 = false := by decide +kernel
example : peerOverlap 0 0 2 2 (3/2) 0 3 1 = true := by decide +kernel
example : peerOverlap 0 0 2 2 1 1 0 1 = false := by decide +kernel
example : insideBox 4 3 2 1 2 2 = true := by decide +kernel
example : insideBox 4 3 2 1 2 3 = false := by decide +kernel
example : priorityLayout 1 [2, 3] 2 = some ([1, 2], [3]) := by decide +kernel
example : priorityLayout 1 [2, 3] 0 = none := by decide +kernel

end DesignVerify

/-! ## Interaction -/

namespace DesignVerify

-- Assume complete task order, distinct stable IDs and working keys. A run of
-- Tab or Shift+Tab stops at the component boundary (none means exit).
def tabStop (ids : List Nat) (i n : Nat) (back : Bool) : Option Nat :=
  if back then if n ≤ i then ids[i - n]? else none else ids[i + n]?

theorem keyboard_paths {ids : List Nat} {i target : Nat} (hi : i < ids.length) (h : target ∈ ids) :
    (∃ n back, tabStop ids i n back = some target) ∧
    tabStop ids i (ids.length - i) false = none ∧ tabStop ids i (i + 1) true = none := by
  obtain ⟨j, hj⟩ := List.mem_iff_getElem?.mp h
  refine ⟨?_, ?_, by simp [tabStop]; omega⟩
  · by_cases fwd : i ≤ j
    · refine ⟨j - i, false, ?_⟩
      change ids[i + (j - i)]? = some target
      rwa [Nat.add_sub_of_le fwd]
    · refine ⟨i - j, true, ?_⟩
      change (if i - j ≤ i then ids[i - (i - j)]? else none) = some target
      rwa [if_pos (Nat.sub_le i j), show i - (i - j) = j by omega]
  · change ids[i + (ids.length - i)]? = none
    rw [Nat.add_sub_of_le (Nat.le_of_lt hi)]
    exact List.getElem?_eq_none (Nat.le_refl _)

-- The documented enclosing control is still eligible even if no items survive.
def recoverFocus (ids : List Nat) (prior fallback : Nat) : Nat :=
  if prior ∈ ids then prior else fallback

theorem focus_recovery (ids : List Nat) (prior fallback : Nat) :
    (prior ∈ ids → recoverFocus ids prior fallback = prior) ∧
    (prior ∉ ids → recoverFocus ids prior fallback = fallback) ∧
    ∃ i : Nat, (ids ++ [fallback])[i]? = some (recoverFocus ids prior fallback) := by
  refine ⟨fun h => if_pos h, fun h => if_neg h, List.mem_iff_getElem?.mp ?_⟩
  by_cases h : prior ∈ ids <;> simp [recoverFocus, h]

inductive ModalKey where
  | entry | tab (index : Nat) (back : Bool) | activate (id : Nat) | escape

-- Disjoint scopes. Return the next active order and routed focus/activation ID.
def routeModal (inside outside : List Nat) (opener fallback : Nat) : ModalKey → List Nat × Option Nat
  | .entry => (inside, inside[0]?)
  | .tab i back =>
    let j := if back then i + inside.length - 1 else i + 1
    (inside, inside[j % inside.length]?)
  | .activate id => (inside, if id ∈ inside then some id else none)
  | .escape => (outside ++ [fallback], some (recoverFocus outside opener fallback))

theorem modal_isolation (xs ys : List Nat) (opener fallback i id : Nat) (back : Bool)
    (h : 0 < xs.length) :
    (∃ x ∈ xs, routeModal xs ys opener fallback .entry = (xs, some x)) ∧
    (∃ x ∈ xs, routeModal xs ys opener fallback (.tab i back) = (xs, some x)) ∧
    (routeModal xs ys opener fallback (.activate id) = (xs, some id) ↔ id ∈ xs) := by
  let j := (if back then i + xs.length - 1 else i + 1) % xs.length
  have hj : j < xs.length := Nat.mod_lt _ h
  exact ⟨⟨xs[0], List.getElem_mem h, congrArg (Prod.mk xs) (List.getElem?_eq_getElem h)⟩,
    ⟨xs[j], List.getElem_mem hj, congrArg (Prod.mk xs) (List.getElem?_eq_getElem hj)⟩,
    by by_cases active : id ∈ xs <;> simp [routeModal, active]⟩

theorem modal_escape (inside prior : List Nat) (keep : Nat → Bool) (opener fallback : Nat) :
    routeModal inside (prior.filter keep) opener fallback .escape =
      (prior.filter keep ++ [fallback], some (if opener ∈ prior ∧ keep opener then opener else fallback)) := by
  simp [routeModal, recoverFocus]

example : routeModal [3, 7] [2] 2 0 (.tab 0 true) = ([3, 7], some 7) := by decide +kernel
example : routeModal [3, 7] [2] 2 0 (.activate 2) = ([3, 7], none) := by decide +kernel
example : routeModal [] [2] 2 0 .entry = ([], none) := by decide +kernel

-- One durable key per intent, fresh for deliberate resubmission. Project an
-- interleaved history onto that key. The effect and saved result are atomic;
-- loss of the reply leaves the client pending. Failure here precedes commit.
inductive IntentState where
  | ready | pending | failed | cancelled | committed (rows : List Nat) (seen : Bool)
  deriving DecidableEq

inductive IntentEvent where
  | submit | fail | cancel | attempt (rows : List Nat) (reply : Bool)

def intentView : IntentState → IntentState
  | .committed _ false => .pending
  | s => s

theorem successful_empty_only (s : IntentState) :
    intentView s = .committed [] true ↔ s = .committed [] true := by
  cases s with
  | committed rows seen => cases seen <;> simp [intentView]
  | _ => simp [intentView]

-- The second component counts actual effects, not responses or stored keys.
def stepIntent (s : IntentState) (e : IntentEvent) : IntentState × Nat :=
  match s, e with
  | .cancelled, _ => (s, 0)
  | .committed rows seen, .attempt _ reply => (.committed rows (seen || reply), 0)
  | .committed _ _, _ => (s, 0)
  | _, .cancel => (.cancelled, 0)
  | _, .submit => (.pending, 0)
  | .pending, .attempt rows reply => (.committed rows reply, 1)
  | .pending, .fail => (.failed, 0)
  | _, _ => (s, 0)

def runIntent (key : Nat) (s : IntentState) : List (Nat × IntentEvent) → IntentState × Nat
  | [] => (s, 0)
  | (k, e) :: es =>
    if k = key then
      let next := stepIntent s e
      let rest := runIntent key next.1 es
      (rest.1, next.2 + rest.2)
    else runIntent key s es

private def commitBudget : IntentState → Nat
  | .committed _ _ | .cancelled => 0
  | _ => 1

theorem submission_at_most_once (key : Nat) (events : List (Nat × IntentEvent)) :
    (runIntent key .ready events).2 ≤ 1 := by
  have bound (s : IntentState) : (runIntent key s events).2 ≤ commitBudget s := by
    induction events generalizing s with
    | nil => exact Nat.zero_le _
    | cons pair es ih =>
      obtain ⟨k, e⟩ := pair
      by_cases h : k = key
      · have cost : (stepIntent s e).2 + commitBudget (stepIntent s e).1 ≤ commitBudget s := by
          cases s <;> cases e <;> simp [stepIntent, commitBudget]
        simp only [runIntent, if_pos h]
        exact Nat.le_trans (Nat.add_le_add (Nat.le_refl _) (ih _)) cost
      · simpa only [runIntent, if_neg h] using ih s
  exact bound .ready

theorem committed_result_stable (key : Nat) (rows : List Nat) (seen : Bool)
    (events : List (Nat × IntentEvent)) :
    ∃ ack, runIntent key (.committed rows seen) events = (.committed rows ack, 0) := by
  induction events generalizing seen with
  | nil => exact ⟨seen, rfl⟩
  | cons pair es ih =>
    obtain ⟨k, e⟩ := pair
    by_cases h : k = key
    · cases e <;> simp only [runIntent, if_pos h, stepIntent, Nat.zero_add] <;> exact ih _
    · simpa only [runIntent, if_neg h] using ih seen

theorem cancel_before_commit (key : Nat) (events : List (Nat × IntentEvent)) :
    runIntent key .pending ((key, .cancel) :: events) = (.cancelled, 0) := by
  have stop : runIntent key .cancelled events = (.cancelled, 0) := by
    induction events with
    | nil => rfl
    | cons pair es ih => obtain ⟨k, e⟩ := pair; simp [runIntent, stepIntent, ih]
  simp [runIntent, stepIntent, stop]

theorem deliberate_submission (key : Nat) (rows : List Nat) (events : List (Nat × IntentEvent))
    (fresh : ∀ p ∈ events, p.1 ≠ key) :
    runIntent key .ready (events ++ [(key, .submit), (key, .attempt rows true)]) =
      (.committed rows true, 1) := by
  induction events with
  | nil => simp [runIntent, stepIntent]
  | cons pair es ih =>
    obtain ⟨k, e⟩ := pair
    have h : k ≠ key := fresh _ List.mem_cons_self
    simp only [List.cons_append, runIntent, if_neg h]
    exact ih (fun p hp => fresh p (List.mem_cons_of_mem _ hp))

-- Witness paths require an actual successful attempt and reply, not eventual delivery.
theorem submission_recovery (k : Nat) (first later : List Nat) :
    let dup : List (Nat × IntentEvent) := [(k, .submit), (k, .submit)]
    let lost : List (Nat × IntentEvent) := dup ++ [(k, .attempt first false)]
    let retry : List (Nat × IntentEvent) := [(k, .submit), (k, .attempt later true)]
    runIntent k .ready dup = (.pending, 0) ∧
    intentView (runIntent k .ready lost).1 = .pending ∧
    runIntent k .ready (lost ++ retry) = (.committed first true, 1) ∧
    runIntent k .ready (dup ++ [(k, .fail)] ++ retry) = (.committed later true, 1) := by
  simp [runIntent, stepIntent, intentView]

example : intentView .failed ≠ .committed [] true := by decide +kernel
example : runIntent 3 .ready [(3, .submit), (3, .attempt [1] false), (2, .submit),
    (3, .submit), (3, .attempt [4] true)] = (.committed [1] true, 1) := by decide +kernel

-- Only decorative frames are none. Actual event routing, feedback, motion
-- suppression and server atomicity still require observation.
theorem reduced_motion_equivalent {S Action : Type} (step : S → Action → S)
    (s : S) (frames : List (Option Action)) :
    (frames.filterMap id).foldl step s =
      frames.foldl (fun t e => match e with | none => t | some a => step t a) s := by
  induction frames generalizing s with
  | nil => rfl
  | cons e es ih => cases e <;> exact ih _

end DesignVerify

/-! ## Information preservation -/

namespace DesignVerify

section
-- Endpoints are supplied graph IDs. A singleton path uses zero edges.
inductive GraphReach (edges : List (Nat × Nat)) : Nat → Nat → Prop where
  | here (x : Nat) : GraphReach edges x x
  | step {x y z : Nat} : (x, y) ∈ edges → GraphReach edges y z → GraphReach edges x z

def pathOK (edges : List (Nat × Nat)) (src dst : Nat) (path : List Nat) : Bool :=
  match path with
  | [] => false
  | [x] => decide (src = x ∧ x = dst)
  | x :: y :: tail => decide (src = x ∧ (x, y) ∈ edges) && pathOK edges y dst (y :: tail)

def cutOK (edges : List (Nat × Nat)) (src dst : Nat) (cut : List Nat) : Bool :=
  decide (src ∈ cut ∧ dst ∉ cut) && edges.all (fun e => decide (e.1 ∈ cut → e.2 ∈ cut))

variable {edges : List (Nat × Nat)} {src via dst : Nat}

theorem path_reachable {path : List Nat} (ok : pathOK edges src dst path = true) :
    GraphReach edges src dst := by
  induction path generalizing src with
  | nil => cases ok
  | cons x tail ih =>
    cases tail with
    | nil =>
      simp only [pathOK, decide_eq_true_eq] at ok
      rw [ok.1, ok.2]
      exact .here _
    | cons y rest =>
      simp only [pathOK, Bool.and_eq_true_iff, decide_eq_true_eq] at ok
      rw [ok.1.1]
      exact .step ok.1.2 (@ih y ok.2)

theorem cut_excludes_reachability {cut : List Nat} (ok : cutOK edges src dst cut = true) :
    ¬ GraphReach edges src dst := by
  simp only [cutOK, Bool.and_eq_true_iff, List.all_eq_true, decide_eq_true_eq] at ok
  have closed : ∀ {x y}, GraphReach edges x y → x ∈ cut → y ∈ cut := by
    intro x y path
    induction path with
    | here => exact id
    | step edge _ ih => exact fun h => ih (ok.2 _ edge h)
  exact fun path => ok.1.2 (closed path ok.1.1)

-- Check the displayed path itself against source edges, not a quotient graph.
-- A report of no path requires a closed cut for this ordered pair.
def collapsedPathOK (source : List (Nat × Nat)) (a b : Nat) (shown : Option (List Nat))
    (cut : List Nat) : Bool :=
  match shown with
  | some path => pathOK source a b path
  | none => cutOK source a b cut

theorem collapse_paths_exact {shown : Option (List Nat)} {cut : List Nat}
    (ok : collapsedPathOK edges src dst shown cut = true) :
    shown.isSome = true ↔ GraphReach edges src dst := by
  cases shown with
  | none =>
    change cutOK edges src dst cut = true at ok
    exact iff_of_false (by decide) (cut_excludes_reachability ok)
  | some path =>
    change pathOK edges src dst path = true at ok
    exact iff_of_true rfl (path_reachable ok)

-- Group members 1 and 2 are disconnected. The cycle through 1 still has an exit.
private def groupLinks : List (Nat × Nat) := [(0,1), (2,3), (1,4), (4,0), (4,5)]
example : collapsedPathOK groupLinks 0 5 (some [0,1,4,5]) [] = true ∧
    collapsedPathOK groupLinks 0 3 none [0,1,4,5] = true := by decide +kernel
example : collapsedPathOK groupLinks 0 3 (some [0,1,2,3]) [] = false ∧
    collapsedPathOK groupLinks 0 5 none [0,1,4] = false := by decide +kernel

-- An edge means parent before child, or prerequisite before dependent content.
def precedenceOK (deps : List (Nat × Nat)) (order : List Nat) : Bool :=
  decide (deps ≠ [] ∧ order.Nodup) && deps.all fun e =>
    decide (e.1 ∈ order ∧ e.2 ∈ order ∧ order.idxOf e.1 < order.idxOf e.2)

theorem dependency_precedes {order : List Nat} (ok : precedenceOK edges order = true)
    (first : (src, via) ∈ edges) (rest : GraphReach edges via dst) :
    src ∈ order ∧ dst ∈ order ∧ order.idxOf src < order.idxOf dst := by
  simp only [precedenceOK, Bool.and_eq_true_iff, List.all_eq_true, decide_eq_true_eq] at ok
  induction rest generalizing src with
  | here => exact ok.2 _ first
  | step edge _ ih =>
    have head := ok.2 _ first
    have tail := @ih _ edge
    exact ⟨head.1, tail.2.1, Nat.lt_trans head.2.2 tail.2.2⟩

theorem hierarchy_acyclic {order : List Nat} (ok : precedenceOK edges order = true)
    (first : (src, via) ∈ edges) : ¬ GraphReach edges via src :=
  fun back => Nat.lt_irrefl _ (dependency_precedes ok first back).2.2

example : precedenceOK [(1,2), (2,3)] [1,2,3] = true ∧
    precedenceOK [(1,2), (2,1)] [1,2] = false := by decide +kernel
end

section
variable {α β κ : Type}

def searchRows (rows : List α) (allow query : α → Bool) : List α :=
  rows.filter fun r => allow r && query r

theorem search_exact (rows : List α) (allow query : α → Bool) (r : α) :
    r ∈ searchRows rows allow query ↔ r ∈ rows ∧ allow r = true ∧ query r = true := by
  simp [searchRows]

theorem filtered_ids_stable (rows : List α) (allow query : α → Bool) (key : α → κ)
    (unique : (rows.map key).Nodup) :
    let ids := (searchRows rows allow query).map key
    List.Sublist ids (rows.map key) ∧ ids.Nodup := by
  intro ids
  have sub : List.Sublist ids (rows.map key) := List.Sublist.map key List.filter_sublist
  exact ⟨sub, sub.nodup unique⟩

private theorem reopen_rows (rows : List α) (encode : α → β) (decode : β → Option α)
    (codec : ∀ r ∈ rows, decode (encode r) = some r) :
    (rows.map encode).mapM decode = some rows := by
  induction rows with
  | nil => rfl
  | cons r rs ih =>
    have head := codec r List.mem_cons_self
    have tail := ih (fun x hx => codec x (List.mem_cons_of_mem r hx))
    simp [head, tail]

-- The per-record codec must preserve every source field, including link endpoints.
theorem export_roundtrip (rows : List α) (allow query : α → Bool)
    (encode : α → β) (decode : β → Option α)
    (codec : ∀ r ∈ rows, allow r = true → query r = true → decode (encode r) = some r) :
    ((searchRows rows allow query).map encode).mapM decode = some (searchRows rows allow query) := by
  apply reopen_rows
  intro r h
  obtain ⟨member, permitted, hit⟩ := (search_exact rows allow query r).mp h
  exact codec r member permitted hit

-- Rendered summaries may truncate or collide. Recover from retained records by ID.
def overviewRows (rows : List α) (key : α → κ) (render : α → β) : List (κ × β) :=
  rows.map fun r => (key r, render r)

def restoreDetails [DecidableEq κ] (rows : List α) (key : α → κ) (view : List (κ × β)) :
    Option (List α) :=
  if (rows.map key).Nodup then
    view.mapM fun entry => rows.find? fun r => decide (key r = entry.1)
  else none

theorem overview_detail_exact [DecidableEq κ] (rows : List α) (key : α → κ) (render : α → β)
    (unique : (rows.map key).Nodup) :
    restoreDetails rows key (overviewRows rows key render) = some rows := by
  rw [restoreDetails, if_pos unique, overviewRows]
  apply reopen_rows
  intro row member
  change rows.find? (fun r => decide (key r = key row)) = some row
  induction rows with
  | nil => cases member
  | cons x xs ih =>
    rw [List.map_cons, List.nodup_cons] at unique
    rcases List.mem_cons.mp member with same | later
    · subst row; simp
    · have ne : key x ≠ key row := fun eq => unique.1 (List.mem_map.mpr ⟨row, later, eq.symm⟩)
      simp [ne, ih unique.2 later]

-- Logical offsets count Unicode code points of the authorised source, not glyphs.
def copyLogical (source : List Char) (start count : Nat) : Option String :=
  if start + count ≤ source.length then some (String.ofList ((source.drop start).take count)) else none

theorem clipboard_selection (before selected after : List Char) :
    (copyLogical (before ++ (selected ++ after)) before.length selected.length).map String.toList =
      some selected := by
  rw [copyLogical, if_pos (by simp only [List.length_append]; omega), List.drop_left, List.take_left]
  simp

theorem clipboard_full_source (text : String) :
    copyLogical text.toList 0 text.toList.length = some text := by
  simp [copyLogical]

example :
    let rows := searchRows [(1,['a','x']), (2,['a','y']), (3,['a','z'])] (fun r => r.1 != 3) (fun _ => true)
    let view := overviewRows rows Prod.fst (fun r => r.2.take 1)
    view = [(1,['a']), (2,['a'])] ∧
      restoreDetails rows Prod.fst view = some [(1,['a','x']), (2,['a','y'])] := by decide +kernel
example : restoreDetails [(1,2), (1,3)] Prod.fst [(1,0)] = none ∧
    copyLogical ['a'] 0 2 = none := by decide +kernel
end

end DesignVerify

/-! ## Color and typography -/

namespace DesignVerify

-- Clamp the fixed foreground to the closed background band. If it lies inside,
-- the worst background is the foreground itself, not either endpoint.
def contrastBand (fg lo hi : Rat) : Bool :=
  decide (0 ≤ fg ∧ fg ≤ 1 ∧ 0 ≤ lo ∧ lo ≤ hi ∧ hi ≤ 1) &&
    contrastAA fg (if fg ≤ lo then lo else if hi ≤ fg then hi else fg)

theorem contrast_band_exact (fg lo hi : Rat) :
    contrastBand fg lo hi = true ↔
      (0 ≤ fg ∧ fg ≤ 1 ∧ 0 ≤ lo ∧ lo ≤ hi ∧ hi ≤ 1) ∧
      ∀ bg : Rat, lo ≤ bg → bg ≤ hi → contrastAA fg bg = true := by
  simp only [contrastBand, Bool.and_eq_true, decide_eq_true_eq]
  constructor
  · rintro ⟨valid, worst⟩
    refine ⟨valid, ?_⟩
    intro bg low high
    simp only [contrastAA, decide_eq_true_eq, Rat.min_def, Rat.max_def] at worst ⊢
    grind
  · rintro ⟨valid, every⟩
    refine ⟨valid, every _ ?_ ?_⟩ <;> grind

theorem contrast_quantifier_gap :
    (∀ bg : Rat, 0 ≤ bg → bg ≤ 1 → ∃ fg : Rat, 0 ≤ fg ∧ fg ≤ 1 ∧ contrastAA fg bg = true) ∧
    ¬ ∃ fg, contrastBand fg 0 1 = true := by
  constructor
  · intro bg low high
    rcases contrast_black_or_white low high with black | white
    · exact ⟨0, Rat.le_refl, by decide, black⟩
    · refine ⟨1, by decide, Rat.le_refl, ?_⟩
      simp only [contrastAA, decide_eq_true_eq, Rat.min_def, Rat.max_def] at white ⊢
      grind
  · rintro ⟨fg, pass⟩
    obtain ⟨⟨low, high, _⟩, every⟩ := (contrast_band_exact fg 0 1).mp pass
    have same := every fg low high
    simp only [contrastAA, decide_eq_true_eq, Rat.min_def, Rat.max_def] at same
    grind

example : contrastAA (7/40) 0 = true ∧ contrastAA (7/40) 1 = true ∧
    contrastBand (7/40) 0 1 = false := by decide +kernel
example : contrastBand 0 (7/40) 1 = true ∧ contrastBand 0 1 (7/40) = false := by decide +kernel

-- One linear channel over an opaque background; t is alpha or gradient position.
def mixChannel (x y t : Rat) : Rat := x + t * (y - x)

theorem gradient_endpoints (x y : Rat) :
    mixChannel x y 0 = x ∧ mixChannel x y 1 = y := by
  unfold mixChannel
  constructor
  · rw [Rat.zero_mul, Rat.add_zero]
  · rw [Rat.one_mul, Rat.add_comm, Rat.sub_add_cancel]

theorem gradient_order {x y s t : Rat} (xy : x ≤ y) (st : s ≤ t) :
    mixChannel x y s ≤ mixChannel x y t ∧
    (x < y → s < t → mixChannel x y s < mixChannel x y t) := by
  unfold mixChannel
  constructor
  · exact Rat.add_le_add_left.mpr
      (Rat.mul_le_mul_of_nonneg_right st ((Rat.le_iff_sub_nonneg x y).mp xy))
  · intro rise step
    exact Rat.add_lt_add_left.mpr
      (Rat.mul_lt_mul_of_pos_right step ((Rat.lt_iff_sub_pos x y).mp rise))

theorem channel_alpha_bounds {lo hi x y t : Rat} (hx : lo ≤ x ∧ x ≤ hi)
    (hy : lo ≤ y ∧ y ≤ hi) (ht : 0 ≤ t ∧ t ≤ 1) :
    lo ≤ mixChannel x y t ∧ mixChannel x y t ≤ hi := by
  have bounded (d : Rat) (hd : 0 ≤ d) : 0 ≤ t * d ∧ t * d ≤ d := by
    refine ⟨Rat.mul_nonneg ht.1 hd, ?_⟩
    simpa only [Rat.one_mul] using Rat.mul_le_mul_of_nonneg_right ht.2 hd
  unfold mixChannel
  rcases Rat.le_total (a := x) (b := y) with h | h
  · have := bounded (y - x) (by grind)
    grind
  · have := bounded (x - y) (by grind)
    rw [← Rat.neg_sub x y, Rat.mul_neg]
    grind

-- Both palettes must name each declared semantic role exactly once. Their
-- order and paint values may differ; a component keeps its role as lookup key.
section
variable {Role Paint : Type} [DecidableEq Role]

def matchedThemeRoles (roles : List Role) (light dark : List (Role × Paint)) : Bool :=
  decide (roles ≠ [] ∧ roles.Nodup ∧ (light.map Prod.fst).Perm roles ∧
    (dark.map Prod.fst).Perm roles)

theorem theme_role_stable {roles : List Role} {light dark : List (Role × Paint)}
    (ok : matchedThemeRoles roles light dark = true) (r : Role) :
    ((∃ c, light.lookup r = some c) ↔ r ∈ roles) ∧
    ((∃ c, dark.lookup r = some c) ↔ r ∈ roles) := by
  simp only [matchedThemeRoles, decide_eq_true_eq] at ok
  have resolve (palette : List (Role × Paint)) (same : (palette.map Prod.fst).Perm roles) :
      (∃ c, palette.lookup r = some c) ↔ r ∈ roles := by
    rw [← Option.isSome_iff_exists, List.lookup_isSome_iff, ← same.mem_iff, List.mem_map]
    exact exists_congr fun _ => and_congr_right fun _ => beq_iff_eq.trans eq_comm
  exact ⟨resolve light ok.2.2.1, resolve dark ok.2.2.2⟩

end

theorem type_scale_order {small large ratio : Rat} (positive : 0 < ratio) (n : Nat) :
    small * ratio ^ n < large * ratio ^ n ↔ small < large :=
  Rat.mul_lt_mul_right (Rat.pow_pos positive)

theorem type_step_grows {base ratio : Rat} (hb : 0 < base) (hr : 1 < ratio) (n : Nat) :
    base * ratio ^ n < base * ratio ^ (n + 1) := by
  have pos := Rat.mul_pos hb (Rat.pow_pos (n := n) (show 0 < ratio by grind))
  rw [Rat.pow_succ, ← Rat.mul_assoc]
  simpa only [Rat.mul_one] using Rat.mul_lt_mul_of_pos_left hr pos

-- Positive ascent and descent magnitudes in em; size, per-side padding and
-- available height in CSS px. Ink bounds are inputs, not inferred from a font.
def fitsLine (size ascent descent pad height : Rat) : Bool :=
  decide (0 < size ∧ 0 < ascent ∧ 0 < descent ∧ 0 ≤ pad ∧ 0 < height ∧
    size * (ascent + descent) + 2 * pad ≤ height)

theorem line_fit_baseline (size ascent descent pad height : Rat) :
    fitsLine size ascent descent pad height = true ↔
      (0 < size ∧ 0 < ascent ∧ 0 < descent ∧ 0 ≤ pad ∧ 0 < height) ∧
      ∃ baseline : Rat, pad ≤ baseline - size * ascent ∧
        baseline + size * descent ≤ height - pad := by
  simp only [fitsLine, decide_eq_true_eq, Rat.mul_add]
  constructor
  · intro fit
    exact ⟨by grind, pad + size * ascent, by grind, by grind⟩
  · rintro ⟨valid, baseline, top, bottom⟩
    grind

theorem resize_capacity {maxSize maxAsc maxDesc size ascent descent pad height : Rat}
    (budget : fitsLine maxSize maxAsc maxDesc pad height = true)
    (s : 0 < size ∧ size ≤ maxSize) (a : 0 < ascent ∧ ascent ≤ maxAsc)
    (d : 0 < descent ∧ descent ≤ maxDesc) : fitsLine size ascent descent pad height = true := by
  simp only [fitsLine, decide_eq_true_eq] at budget ⊢
  have := Rat.mul_le_mul_of_nonneg_right s.2 (show 0 ≤ maxAsc + maxDesc by grind)
  have := Rat.mul_le_mul_of_nonneg_left (show ascent + descent ≤ maxAsc + maxDesc by grind)
    (Rat.le_of_lt s.1)
  grind

theorem line_ink_nonoverlap {s a d pad h y₁ y₂ bottom top : Rat}
    (fits : fitsLine s a d pad h = true) (baselines : y₁ + h ≤ y₂)
    (firstInk : bottom ≤ y₁ + s * d) (nextInk : y₂ - s * a ≤ top) :
    bottom + 2 * pad ≤ top ∧ bottom ≤ top := by
  simp only [fitsLine, decide_eq_true_eq, Rat.mul_add] at fits
  grind

example : fitsLine 16 1 (1/4) 2 24 = true ∧ fitsLine 16 1 (1/4) 2 23 = false ∧
    fitsLine 16 1 (-1/4) 2 24 = false := by decide +kernel

end DesignVerify

/-! ## Weighted position -/

namespace DesignVerify

-- Each sample gives a coordinate projected onto one common axis and a supplied
-- nonnegative mass. The model neither chooses weights nor predicts perception.
-- Totals are mass and first moment (coordinate units times mass).
def centroidTotals : List (Rat × Nat) → Nat × Rat
  | [] => (0, 0)
  | p :: ps =>
    let t := centroidTotals ps
    (p.2 + t.1, p.1 * p.2 + t.2)

def centroid (samples : List (Rat × Nat)) : Option Rat :=
  let t := centroidTotals samples
  if 0 < t.1 then some (t.2 / t.1) else none

theorem centroid_unavailable (samples : List (Rat × Nat)) :
    centroid samples = none ↔ (centroidTotals samples).1 = 0 := by
  cases h : (centroidTotals samples).1 <;> simp [centroid, h]

private theorem centroid_moment_bounds (samples : List (Rat × Nat)) (lo hi : Rat)
    (inside : ∀ p ∈ samples, lo ≤ p.1 ∧ p.1 ≤ hi) :
    lo * (centroidTotals samples).1 ≤ (centroidTotals samples).2 ∧
    (centroidTotals samples).2 ≤ hi * (centroidTotals samples).1 := by
  induction samples with
  | nil => simp [centroidTotals]
  | cons p ps ih =>
    have head := inside p List.mem_cons_self
    have tail := ih (fun q hq => inside q (List.mem_cons_of_mem p hq))
    have w : 0 ≤ (p.2 : Rat) := Rat.natCast_nonneg
    simp only [centroidTotals, Rat.natCast_add, Rat.mul_add]
    exact ⟨Rat.le_trans (Rat.add_le_add_right.mpr (Rat.mul_le_mul_of_nonneg_right head.1 w))
        (Rat.add_le_add_left.mpr tail.1),
      Rat.le_trans (Rat.add_le_add_right.mpr (Rat.mul_le_mul_of_nonneg_right head.2 w))
        (Rat.add_le_add_left.mpr tail.2)⟩

theorem centroid_bounds {samples : List (Rat × Nat)} {lo hi c : Rat}
    (inside : ∀ p ∈ samples, lo ≤ p.1 ∧ p.1 ≤ hi) (reported : centroid samples = some c) :
    lo ≤ c ∧ c ≤ hi := by
  by_cases positive : 0 < (centroidTotals samples).1
  · simp only [centroid, if_pos positive, Option.some.injEq] at reported
    subst c
    have hp := Rat.natCast_pos.mpr positive
    have bounds := centroid_moment_bounds samples lo hi inside
    refine ⟨Rat.le_of_mul_le_mul_right ?_ hp, Rat.le_of_mul_le_mul_right ?_ hp⟩
    · rw [Rat.div_mul_cancel (Rat.ne_of_gt hp)]
      exact bounds.1
    · rw [Rat.div_mul_cancel (Rat.ne_of_gt hp)]
      exact bounds.2
  · simp [centroid, positive] at reported

-- Weights stay fixed. Negative scale reverses the axis; zero collapses it.
def axisAffine (scale shift : Rat) (p : Rat × Nat) : Rat × Nat :=
  (scale * p.1 + shift, p.2)

private theorem centroid_affine_totals (samples : List (Rat × Nat)) (scale shift : Rat) :
    centroidTotals (samples.map (axisAffine scale shift)) =
      ((centroidTotals samples).1,
       scale * (centroidTotals samples).2 + shift * (centroidTotals samples).1) := by
  induction samples with
  | nil => simp [centroidTotals, Rat.add_zero]
  | cons p ps ih =>
    simp only [List.map_cons, centroidTotals, ih, axisAffine, Rat.natCast_add,
      Rat.mul_add, Rat.add_mul, Rat.mul_assoc, Rat.add_assoc]
    rw [Rat.add_left_comm (shift * p.2)]

theorem centroid_affine (samples : List (Rat × Nat)) (scale shift : Rat) :
    centroid (samples.map (axisAffine scale shift)) =
      (centroid samples).map (fun c => scale * c + shift) := by
  by_cases positive : 0 < (centroidTotals samples).1
  · have nz := Rat.ne_of_gt (Rat.natCast_pos.mpr positive)
    simp only [centroid, centroid_affine_totals, if_pos positive, Option.map_some,
      Rat.div_def, Rat.add_mul, Rat.mul_assoc, Rat.mul_inv_cancel _ nz, Rat.mul_one]
  · simp [centroid, centroid_affine_totals, positive]

-- Signed, dimensionless offset from a reference coordinate; extent must be
-- positive and in the same units. Both the reference and extent move with the axis.
def centroidDisplacement (samples : List (Rat × Nat)) (reference extent : Rat) : Option Rat :=
  if 0 < extent then (centroid samples).map (fun c => (c - reference) / extent) else none

theorem centroid_displacement_invariant (samples : List (Rat × Nat))
    (reference extent scale shift : Rat) (positive : 0 < scale) :
    centroidDisplacement (samples.map (axisAffine scale shift))
        (scale * reference + shift) (scale * extent) =
      centroidDisplacement samples reference extent := by
  simp only [centroidDisplacement, centroid_affine, Rat.mul_pos_iff_of_pos_left positive]
  by_cases size : 0 < extent
  · simp only [if_pos size]
    cases centroid samples with
    | none => rfl
    | some c =>
      simp only [Option.map_some, Option.some.injEq]
      have eq : (c - reference) / extent * (scale * extent) =
          scale * c + shift - (scale * reference + shift) := by
        rw [Rat.mul_comm scale extent, ← Rat.mul_assoc, Rat.div_mul_cancel (Rat.ne_of_gt size),
          Rat.mul_comm _ scale, Rat.sub_eq_add_neg, Rat.mul_add, Rat.mul_neg]
        grind
      rw [← eq, Rat.mul_div_cancel (Rat.ne_of_gt (Rat.mul_pos positive size))]
  · simp only [if_neg size]

theorem centroid_perm {xs ys : List (Rat × Nat)} (same : xs.Perm ys) :
    centroid xs = centroid ys := by
  have totals : centroidTotals xs = centroidTotals ys := by
    induction same with
    | nil => rfl
    | cons _ _ ih => simp only [centroidTotals, ih]
    | swap =>
      simp only [centroidTotals]
      rw [Nat.add_left_comm, Rat.add_left_comm]
    | trans _ _ ih₁ ih₂ => exact ih₁.trans ih₂
  simp only [centroid, totals]

-- Reflection preserves multiplicities and weights, in any order. Samples on
-- the symmetry axis may pair with themselves.
theorem centroid_reflection_pairs (samples : List (Rat × Nat)) (center : Rat)
    (positive : 0 < (centroidTotals samples).1)
    (paired : (samples.map (axisAffine (-1) (2 * center))).Perm samples) :
    centroid samples = some center := by
  have fixed := (centroid_affine samples (-1) (2 * center)).symm.trans (centroid_perm paired)
  simp only [centroid, if_pos positive, Option.map_some, Option.some.injEq] at fixed
  simp only [centroid, if_pos positive, Option.some.injEq]
  grind

example : centroid [] = none := by decide +kernel
example : centroid [(2, 0), (9, 0)] = none := by decide +kernel
example : centroid [(0, 1), (6, 3)] = some (9 / 2) := by decide +kernel
example : centroid (List.map (axisAffine 1 (-2)) [(0, 1), (6, 3)]) = some (5 / 2) := by decide +kernel
example : centroid [(-3, 2), (5, 1), (11, 2), (3, 1)] = some 4 := by decide +kernel
example : centroidDisplacement [(0, 1), (6, 3)] 3 6 = some (1 / 4) := by decide +kernel
example : centroidDisplacement [(1, 2)] 0 0 = none := by decide +kernel

end DesignVerify

/-! ## Target constraints -/

namespace DesignVerify

-- Pairs are (all pointers, additional touch floor), in the same CSS px units.
private def inputMinimum (floors : Rat × Rat) : Bool → Rat
  | false => floors.1
  | true => max floors.1 floors.2

def targetMinimum (policy profile : Rat × Rat) (touch : Bool) : Rat :=
  max (inputMinimum policy touch) (inputMinimum profile touch)

private theorem target_max_le (a b x : Rat) : max a b ≤ x ↔ a ≤ x ∧ b ≤ x := by
  simp only [Rat.max_def]
  grind

theorem target_minimum_exact (policy profile : Rat × Rat) (touch : Bool) (x : Rat) :
    targetMinimum policy profile touch ≤ x ↔
      policy.1 ≤ x ∧ profile.1 ≤ x ∧ (touch = true → policy.2 ≤ x ∧ profile.2 ≤ x) := by
  cases touch <;> simp only [targetMinimum, inputMinimum, target_max_le] <;> grind

-- Only the vertical hit extent is constrained here, not text, padding or other controls.
def targetRow (policy profile : Rat × Rat) (touch : Bool) (cap : Rat) : Option Rat :=
  feasibleSize (inputMinimum policy touch, cap) (inputMinimum profile touch, cap)

theorem target_row_witness (policy profile : Rat × Rat) (touch : Bool) (cap x : Rat) :
    targetRow policy profile touch cap = some x ↔ x = targetMinimum policy profile touch ∧ x ≤ cap := by
  simp only [targetRow, feasibleSize, combineBounds, targetMinimum, Rat.min_def]
  grind

theorem target_row_conflict (policy profile : Rat × Rat) (touch : Bool) (cap : Rat) :
    targetRow policy profile touch cap = none ↔
      ¬ ∃ x, x ≤ cap ∧ policy.1 ≤ x ∧ profile.1 ≤ x ∧ (touch = true → policy.2 ≤ x ∧ profile.2 ≤ x) := by
  rw [targetRow, feasible_size_conflict]
  apply not_congr
  apply exists_congr
  intro x
  rw [← bounds_compose, ← target_minimum_exact]
  simp only [withinBounds, decide_eq_true_eq, combineBounds, targetMinimum, Rat.min_def]
  grind

-- Compare the selected rule, recommendation, conflict and witness with the declared inputs.
def targetBrief (policy profile : Rat × Rat) (mouse touch pen : Bool) (cap : Option Rat) :
    Bool × Option Rat × Bool × Option Rat :=
  if mouse || touch || pen then
    let witness := cap.bind (targetRow policy profile touch)
    (true, some (targetMinimum policy profile touch), cap.isSome && witness.isNone, witness)
  else (false, none, false, none)

example : targetBrief (1, 2) (5 / 2, 2) false true true (some 2) = (true, some (5 / 2), true, none) ∧
    targetBrief (1, 2) (5 / 2, 2) false true false (some (5 / 2)) =
      (true, some (5 / 2), false, some (5 / 2)) := by decide +kernel

example : targetBrief (1, 2) (1, 2) false false false (some 1) = (false, none, false, none) ∧
    targetBrief (1, 2) (1, 2) true false false none = (true, some 1, false, none) := by decide +kernel

end DesignVerify

/-! ## Profile calculations -/

namespace DesignVerify

-- The viewing calculation supplies degrees per CSS px. The same conversion
-- applies to body x-height and to the cap height of each uppercase role.
def angularFloor (target pxDeg fraction : Rat) (sizes : List Rat) : Bool :=
  decide (sizes ≠ []) && sizes.all fun size => decide (target ≤ size * (pxDeg * fraction))

theorem angular_floor_exact (target pxDeg fraction : Rat) (sizes : List Rat)
    (pixel : 0 < pxDeg) (metric : 0 < fraction) :
    angularFloor target pxDeg fraction sizes = true ↔
      sizes ≠ [] ∧ ∀ size ∈ sizes, target / (pxDeg * fraction) ≤ size := by
  have positive := Rat.mul_pos pixel metric
  simp only [angularFloor, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true]
  constructor
  · rintro ⟨ne, hits⟩
    refine ⟨ne, fun size mem => Rat.le_of_mul_le_mul_right ?_ positive⟩
    rw [Rat.div_mul_cancel (Rat.ne_of_gt positive)]
    exact hits size mem
  · rintro ⟨ne, hits⟩
    refine ⟨ne, fun size mem => ?_⟩
    have h := Rat.mul_le_mul_of_nonneg_right (hits size mem) (Rat.le_of_lt positive)
    rwa [Rat.div_mul_cancel (Rat.ne_of_gt positive)] at h

-- Each pair is a role size and the stem fraction at its configured weight.
def stemFloor (threshold dpr : Rat) (roles : List (Rat × Rat)) : Bool :=
  roles.all fun r => decide (threshold ≤ r.1 * r.2 * dpr)

theorem stem_floor_monotone {threshold dpr small ratio size density : Rat}
    {roles : List (Rat × Rat)} (ok : stemFloor threshold dpr roles = true)
    (member : (small, ratio) ∈ roles) (metric : 0 ≤ ratio)
    (larger : 0 ≤ small ∧ small ≤ size) (denser : 0 ≤ dpr ∧ dpr ≤ density) :
    threshold ≤ size * ratio * density := by
  simp only [stemFloor, List.all_eq_true, decide_eq_true_eq] at ok
  have grow := Rat.mul_le_mul_of_nonneg_right larger.2 metric
  exact Rat.le_trans (ok _ member) (Rat.le_trans (Rat.mul_le_mul_of_nonneg_right grow denser.1)
    (Rat.mul_le_mul_of_nonneg_left denser.2 (Rat.mul_nonneg (Rat.le_trans larger.1 larger.2) metric)))

def inlineMono (size sans mono : Rat) : Rat := size * sans / mono

theorem inline_mono_match (size sans mono proposed : Rat) (positive : 0 < mono) :
    proposed = inlineMono size sans mono ↔ proposed * mono = size * sans := by
  constructor
  · rintro rfl
    exact Rat.div_mul_cancel (Rat.ne_of_gt positive)
  · intro same
    rw [inlineMono, ← same, Rat.mul_div_cancel (Rat.ne_of_gt positive)]

-- Positive is above the centre. The two midpoints share a baseline, not
-- necessarily the centre of any rendered glyph or icon.
def capOffset (size cap ascent descent : Rat) : Rat := (cap - ascent + descent) * size / 2

theorem cap_midpoint_offset (size cap ascent descent baseline : Rat) :
    capOffset size cap ascent descent =
      (baseline + cap * size + baseline) / 2 -
      (baseline + ascent * size + (baseline - descent * size)) / 2 := by
  simp only [capOffset, Rat.div_def, Rat.sub_eq_add_neg, Rat.add_mul, Rat.neg_mul]
  grind

def firstAdequate (size : Rat) (slots : List Rat) : Option Rat :=
  slots.find? fun s => decide (size ≤ s)

theorem zoom_floor_exists (size : Rat) (slots : List Rat) :
    (firstAdequate size slots).isSome = true ↔ ∃ s ∈ slots, size ≤ s := by
  simp [firstAdequate]

theorem zoom_floor_minimal {size selected : Rat} {slots : List Rat}
    (sorted : slots.Pairwise (· < ·)) (chosen : firstAdequate size slots = some selected) :
    selected ∈ slots ∧ size ≤ selected ∧ ∀ s ∈ slots, size ≤ s → selected ≤ s := by
  unfold firstAdequate at chosen
  have eligible := List.find?_some chosen
  refine ⟨List.mem_of_find?_eq_some chosen, of_decide_eq_true eligible, ?_⟩
  obtain ⟨_, before, after, rfl, skipped⟩ := List.find?_eq_some_iff_append.mp chosen
  intro s member enough
  rcases List.mem_append.mp member with early | late
  · have miss := skipped s early
    simp [enough] at miss
  · rcases List.mem_cons.mp late with rfl | later
    · exact Rat.le_refl
    · exact Rat.le_of_lt (List.rel_of_pairwise_cons (List.pairwise_append.mp sorted).2.1 later)

example : angularFloor 1 (1/5) (1/2) [10] = true ∧ angularFloor 1 (1/5) (1/2) [10,9] = false ∧
    firstAdequate 18 [14,18] = some 18 ∧ firstAdequate 19 [14,18] = none := by decide +kernel

-- IDs preserve equality. For shortcuts, each position represents one action
-- and each key is interned after the host-independent profile normalization.
def distinctKeys (keys : List Nat) : Bool := decide keys.Nodup

theorem distinct_keys_exact (keys : List Nat) :
    distinctKeys keys = true ↔ ∀ i j (hi : i < keys.length) (hj : j < keys.length),
      keys[i] = keys[j] → i = j := by
  simp only [distinctKeys, decide_eq_true_eq, List.Nodup, List.pairwise_iff_getElem]
  constructor
  · intro h i j hi hj eq
    rcases Nat.lt_trichotomy i j with earlier | same | later
    · exact (h i j hi hj earlier eq).elim
    · exact same
    · exact (h j i hj hi later eq.symm).elim
  · intro unique i j hi hj before eq
    exact Nat.ne_of_lt before (unique i j hi hj eq)

def roleCountOK (lo hi : Rat) (roles : List Nat) : Bool :=
  withinBounds (lo, hi) roles.length && distinctKeys roles

theorem role_count_exact (lo hi : Rat) (roles : List Nat) :
    roleCountOK lo hi roles = true ↔ lo ≤ roles.length ∧ (roles.length : Rat) ≤ hi ∧
      ∀ i j (hi : i < roles.length) (hj : j < roles.length), roles[i] = roles[j] → i = j := by
  simp only [roleCountOK, withinBounds, Bool.and_eq_true, decide_eq_true_eq, distinct_keys_exact, and_assoc]

-- Only the sans face has requested role weights. Both faces have independent
-- asset and stem declarations, not evidence that a particular font loaded.
def weightDomain (requested assets stems : List Nat) : Bool :=
  decide (assets ≠ [] ∧ assets.Nodup ∧ assets.Perm stems) &&
    requested.all fun w => decide (w ∈ assets)

theorem weight_domain_coverage {requested assets stems : List Nat}
    (ok : weightDomain requested assets stems = true) :
    (assets ≠ [] ∧ assets.Nodup ∧ stems.Nodup) ∧ (∀ w, w ∈ assets ↔ w ∈ stems) ∧
      ∀ w ∈ requested, w ∈ assets ∧ w ∈ stems := by
  simp only [weightDomain, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true] at ok
  obtain ⟨⟨ne, unique, same⟩, found⟩ := ok
  exact ⟨⟨ne, unique, same.nodup unique⟩, fun _ => same.mem_iff,
    fun w h => ⟨found w h, same.subset (found w h)⟩⟩

example : roleCountOK 2 3 [0,1] = true ∧ distinctKeys [0,1,0] = false ∧
    weightDomain [0,1] [0] [0] = false ∧ weightDomain [] [0] [] = false := by decide +kernel

-- This is a bound on supplied luminance, not on perception or masking.
theorem polarity_margin (lo hi ink margin : Rat) (radius : 0 ≤ margin) :
    withinBounds (lo + margin, hi - margin) ink = true ↔
      ∀ actual, axisGap actual ink ≤ margin → withinBounds (lo, hi) actual = true := by
  simp only [withinBounds, decide_eq_true_eq, axisGap, Rat.max_def]
  constructor
  · intro valid actual near
    grind
  · intro all
    have lower := all (ink - margin) (by grind)
    have upper := all (ink + margin) (by grind)
    grind

theorem surface_step_positive (a b : Rat) : 0 < axisGap a b ↔ a ≠ b := by
  simp only [axisGap, Rat.max_def]
  grind

-- Compute integral multiples in CSS units, allowing fractional grid pitches.
def cardGrid (unit : Rat) (cards : List (List Rat)) : Bool :=
  cards.all fun parts => parts.all fun h => decide (h = ((h / unit).floor : Rat) * unit)

private theorem grid_sum {unit : Rat} {parts : List Rat}
    (aligned : ∀ h ∈ parts, h = ((h / unit).floor : Rat) * unit) :
    ∃ n : Int, parts.sum = (n : Rat) * unit := by
  induction parts with
  | nil => exact ⟨0, by simp⟩
  | cons h hs ih =>
    obtain ⟨n, total⟩ := ih fun p hp => aligned p (List.mem_cons_of_mem _ hp)
    refine ⟨(h / unit).floor + n, ?_⟩
    rw [List.sum_cons, Rat.intCast_add, Rat.add_mul, ← total, ← aligned h List.mem_cons_self]

theorem card_prefix_grid {unit : Rat} {cards : List (List Rat)} {parts : List Rat}
    (ok : cardGrid unit cards = true) (member : parts ∈ cards) (count : Nat) :
    (∃ n : Int, parts.sum = (n : Rat) * unit) ∧
    ∃ n : Int, (parts.take count).sum = (n : Rat) * unit := by
  simp only [cardGrid, List.all_eq_true, decide_eq_true_eq] at ok
  exact ⟨grid_sum (ok parts member), grid_sum fun p hp => ok parts member p (List.mem_of_mem_take hp)⟩

-- Completeness plus adjacent constraints determines the entire stack. Neither
-- extra layers nor a locally reversed pair can pass as an ordered hierarchy.
def layerOrderOK (required order : List Nat) : Bool :=
  decide (required.Perm order) && precedenceOK (required.zip required.tail) order

private theorem layer_indices (order : List Nat) (unique : order.Nodup) :
    order.Pairwise (fun x y => order.idxOf x < order.idxOf y) := by
  induction order with
  | nil => exact .nil
  | cons a as ih =>
    obtain ⟨fresh, rest⟩ := List.nodup_cons.mp unique
    have index {b : Nat} (mem : b ∈ as) : (a :: as).idxOf b = as.idxOf b + 1 := by
      have ne : a ≠ b := fun eq => fresh (eq.symm ▸ mem)
      rw [List.idxOf_cons, beq_eq_false_iff_ne.mpr ne]
      rfl
    refine .cons (fun b hb => ?_) ?_
    · rw [List.idxOf_cons_self, index hb]
      exact Nat.zero_lt_succ _
    · apply (ih rest).imp_of_mem
      intro b c hb hc lt
      rw [index hb, index hc]
      exact Nat.succ_lt_succ lt

private theorem adjacent_indices (required order : List Nat)
    (adjacent : ∀ e ∈ required.zip required.tail, order.idxOf e.1 < order.idxOf e.2) :
    required.Pairwise (fun x y => order.idxOf x < order.idxOf y) := by
  induction required with
  | nil => exact .nil
  | cons a as ih =>
    cases as with
    | nil => simp
    | cons b bs =>
      have first : order.idxOf a < order.idxOf b := adjacent (a, b) List.mem_cons_self
      have rest := ih (fun e he => adjacent e (List.mem_cons_of_mem _ he))
      refine .cons ?_ rest
      intro c hc
      rcases List.mem_cons.mp hc with rfl | later
      · exact first
      · exact Nat.lt_trans first (List.rel_of_pairwise_cons rest later)

theorem layer_order_unique {required order : List Nat} (ok : layerOrderOK required order = true) :
    required = order ∧ order.Nodup ∧ ∀ a b, (a, b) ∈ required.zip required.tail →
      ¬ GraphReach (required.zip required.tail) b a := by
  simp only [layerOrderOK, Bool.and_eq_true, decide_eq_true_eq] at ok
  have check := ok.2
  simp only [precedenceOK, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true] at check
  refine ⟨?_, check.1.2, fun _ _ edge => hierarchy_acyclic ok.2 edge⟩
  refine List.Perm.eq_of_pairwise (le := fun a b => order.idxOf a < order.idxOf b) ?_
    (adjacent_indices required order fun e he => (check.2 e he).2.2) (layer_indices order check.1.2) ok.1
  intro a b _ _ ab ba
  exact (Nat.lt_irrefl _ (Nat.lt_trans ab ba)).elim

example : cardGrid (1/2) [[1, 3/2]] = true ∧ cardGrid 2 [[1,1]] = false ∧
    layerOrderOK [0,1,2] [0,1,2] = true ∧ layerOrderOK [0,1,2] [0,2,1] = false ∧
    layerOrderOK [0,1] [0,1,2] = false := by decide +kernel

end DesignVerify

/-! ## Graph operations -/

namespace DesignVerify

abbrev GraphPoint := Rat × Rat
abbrev GraphBox := GraphPoint × GraphPoint -- origin and size
abbrev GraphSegment := GraphPoint × GraphPoint -- directed endpoints

section
-- Parent edges point upwards. A decreasing witness rules out extraneous cycles.
def groupClosureOK (parents : List (Nat × Nat)) (selected moved : List Nat) : Bool :=
  selected.all (fun n => decide (n ∈ moved)) &&
  parents.all (fun e => decide (e.2 ∈ moved → e.1 ∈ moved)) &&
  moved.all (fun n => decide (n ∈ selected) ||
    parents.any (fun e => decide (e.1 = n ∧ e.2 < n ∧ e.2 ∈ moved)))

variable {parents : List (Nat × Nat)} {selected moved : List Nat} {n : Nat}

theorem group_closure_exact (ok : groupClosureOK parents selected moved = true) :
    n ∈ moved ↔ ∃ a ∈ selected, GraphReach parents n a := by
  simp only [groupClosureOK, Bool.and_eq_true_iff, List.all_eq_true, Bool.or_eq_true,
    List.any_eq_true, decide_eq_true_eq] at ok
  constructor
  · induction n using Nat.strongRecOn with
    | ind n ih =>
      intro member
      rcases ok.2 n member with chosen | ⟨⟨child, parent⟩, edge, eq, lt, present⟩
      · exact ⟨n, chosen, .here n⟩
      · change child = n at eq
        subst child
        obtain ⟨a, ha, path⟩ := ih parent lt present
        exact ⟨a, ha, .step edge path⟩
  · rintro ⟨a, chosen, path⟩
    have closed : ∀ {x y}, GraphReach parents x y → y ∈ moved → x ∈ moved := by
      intro x y walk
      induction walk with
      | here => exact id
      | step edge _ ih => exact fun h => ok.1.2 _ edge (ih h)
    exact closed path (ok.1.1 a chosen)

def shiftGraphBox (b : GraphBox) (δ : GraphPoint) : GraphBox :=
  ((b.1.1 + δ.1, b.1.2 + δ.2), b.2)

-- The caller supplies the pre-move IDs except ancestors independently allowed to refit.
def groupMoveOK (links : List (Nat × Nat)) (roots members : List Nat) (δ : GraphPoint)
    (expected : List Nat) (rows : List (Nat × GraphBox × GraphBox)) : Bool :=
  decide (roots ≠ []) && partitionOK expected (rows.map Prod.fst) &&
  members.all (fun n => decide (n ∈ expected)) &&
  groupClosureOK links roots members && rows.all fun r =>
    decide (r.2.2 = if r.1 ∈ members then shiftGraphBox r.2.1 δ else r.2.1)

variable {δ : GraphPoint} {expected : List Nat} {rows : List (Nat × GraphBox × GraphBox)}
  {before after : GraphBox}

theorem group_move_coverage (ok : groupMoveOK parents selected moved δ expected rows = true) :
    selected ≠ [] ∧ expected ≠ [] ∧ expected.Pairwise (· < ·) ∧
      expected = rows.map Prod.fst ∧ ∀ i ∈ moved, i ∈ expected := by
  simp only [groupMoveOK, Bool.and_eq_true_iff, partition_exact, List.all_eq_true,
    decide_eq_true_eq, and_assoc] at ok
  obtain ⟨chosen, nonempty, sorted, ids, included, _⟩ := ok
  exact ⟨chosen, nonempty, sorted, ids, included⟩

theorem group_moves_once (ok : groupMoveOK parents selected moved δ expected rows = true)
    (row : (n, before, after) ∈ rows) {a : Nat} (chosen : a ∈ selected) (path : GraphReach parents n a) :
    after = shiftGraphBox before δ := by
  simp only [groupMoveOK, Bool.and_eq_true_iff, List.all_eq_true, decide_eq_true_eq] at ok
  have member : n ∈ moved := (group_closure_exact ok.1.2).mpr ⟨a, chosen, path⟩
  simpa only [if_pos member] using ok.2 _ row

theorem group_nonmembers_fixed (ok : groupMoveOK parents selected moved δ expected rows = true)
    (row : (n, before, after) ∈ rows) (outside : ¬∃ a ∈ selected, GraphReach parents n a) :
    after = before := by
  simp only [groupMoveOK, Bool.and_eq_true_iff, List.all_eq_true, decide_eq_true_eq] at ok
  have fixed : n ∉ moved := fun h => outside ((group_closure_exact ok.1.2).mp h)
  simpa only [if_neg fixed] using ok.2 _ row

example : groupClosureOK [(1,0), (2,1)] [0,2] [0,1,2] = true ∧
    groupClosureOK [(1,0), (2,1)] [0,2] [0,2] = false ∧
    groupClosureOK [(1,0)] [0] [0,1,2] = false := by decide +kernel

private def parentRow : Nat × GraphBox × GraphBox := (0, ((0,0),(4,4)), ((2,0),(4,4)))
private def childRow : Nat × GraphBox × GraphBox := (1, ((1,1),(1,1)), ((3,1),(1,1)))
private def peerRow : Nat × GraphBox × GraphBox := (2, ((8,0),(1,1)), ((8,0),(1,1)))

-- Selecting a child and its parent still moves the child only once, and not the peer.
example :
    let move := groupMoveOK [(1,0)] [0,1] [0,1] (2,0) [0,1,2]
    move [parentRow, childRow, peerRow] = true ∧
      move [parentRow, (1, ((1,1),(1,1)), ((5,1),(1,1))), peerRow] = false ∧
      move [parentRow, childRow, (2, ((8,0),(1,1)), ((10,0),(1,1)))] = false := by decide +kernel

-- Even matching inventories cannot omit a moved descendant or repeat an ID.
example :
    let move := groupMoveOK [(1,0)] [0] [0,1] (2,0)
    move [0,1] [parentRow, childRow] = true ∧
      move [0,1,2] [parentRow, childRow] = false ∧
      move [0,1] [parentRow, childRow, peerRow] = false ∧
      move [0,1,1] [parentRow, childRow, childRow] = false ∧
      move [0] [parentRow] = false ∧
      groupMoveOK [] [] [] (2,0) [2] [peerRow] = false := by decide +kernel
end

section
def graphBoundary (b : GraphBox) (p : GraphPoint) : Bool :=
  let r := b.1.1 + b.2.1
  let bot := b.1.2 + b.2.2
  decide (((p.1 = b.1.1 ∨ p.1 = r) ∧ b.1.2 ≤ p.2 ∧ p.2 ≤ bot) ∨
    ((p.2 = b.1.2 ∨ p.2 = bot) ∧ b.1.1 ≤ p.1 ∧ p.1 ≤ r))

def graphSide (s : GraphSegment) (p : GraphPoint) : Rat :=
  (s.2.1 - s.1.1) * (p.2 - s.1.2) - (s.2.2 - s.1.2) * (p.1 - s.1.1)

def graphDot (s t : GraphSegment) : Rat :=
  (s.2.1 - s.1.1) * (t.2.1 - t.1.1) + (s.2.2 - s.1.2) * (t.2.2 - t.1.2)

def graphSegments (points : List GraphPoint) := points.zip points.tail

def graphCorners (points : List GraphPoint) :=
  let segments := graphSegments points
  segments.zip segments.tail

-- A collinear reversal still changes direction; a subdivision of a straight run does not.
def routeTurns (points : List GraphPoint) : Nat :=
  (graphCorners points).countP fun p => decide (¬(graphSide p.1 p.2.1 = graphSide p.1 p.2.2 ∧
    0 < graphDot p.1 p.2))

theorem zero_turns_exact (points : List GraphPoint) :
    routeTurns points = 0 ↔ ∀ p ∈ graphCorners points,
      graphSide p.1 p.2.1 = graphSide p.1 p.2.2 ∧ 0 < graphDot p.1 p.2 := by
  simp [routeTurns, List.countP_eq_zero]

def directedRouteOK (src dst : GraphBox) (points : List GraphPoint) (turns : Nat) : Bool :=
  decide (2 ≤ points.length) && points.head?.any (graphBoundary src) &&
  points.getLast?.any (graphBoundary dst) && (graphSegments points).all (fun s => decide (s.1 ≠ s.2)) &&
  decide (routeTurns points = turns)

variable {src dst : GraphBox} {points : List GraphPoint} {turns : Nat}

theorem directed_route_sound (ok : directedRouteOK src dst points turns = true) :
    (∃ p, points.head? = some p ∧ graphBoundary src p = true) ∧
    (∃ q, points.getLast? = some q ∧ graphBoundary dst q = true) ∧
    (∀ s ∈ graphSegments points, s.1 ≠ s.2) ∧ routeTurns points = turns := by
  simp only [directedRouteOK, Bool.and_eq_true_iff, Option.any_eq_true, List.all_eq_true,
    decide_eq_true_eq] at ok
  exact ⟨ok.1.1.1.2, ok.1.1.2, ok.1.2, ok.2⟩

theorem directed_route_reversal (ok : directedRouteOK src dst points turns = true)
    (separate : ∀ p, graphBoundary src p = true → graphBoundary dst p = false) (k : Nat) :
    directedRouteOK src dst points.reverse k = false := by
  cases h : directedRouteOK src dst points.reverse k with
  | false => rfl
  | true =>
    obtain ⟨p, head, start⟩ := (directed_route_sound ok).1
    obtain ⟨q, last, finish⟩ := (directed_route_sound h).2.1
    rw [List.getLast?_reverse, head] at last
    have eq := Option.some.inj last
    subst q
    rw [separate p start] at finish
    cases finish

example : directedRouteOK ((0,0),(2,2)) ((8,0),(2,2)) [(2,1),(4,1),(8,1)] 0 = true ∧
    directedRouteOK ((0,0),(2,2)) ((8,0),(2,2)) [(2,1),(2,1),(8,1)] 1 = false ∧
    routeTurns [(0,0),(2,0),(1,0)] = 1 := by decide +kernel
end

section
-- The signed side varies affinely along the other segment. Require a unique interior zero,
-- not an endpoint contact or coincident supporting lines.
def interiorZero (x y : Rat) : Prop := x ≠ y ∧ ∃ u : Rat, 0 < u ∧ u < 1 ∧ u * (y - x) = -x

private theorem strict_straddle_iff (x y : Rat) :
    (x < 0 ∧ 0 < y ∨ y < 0 ∧ 0 < x) ↔ interiorZero x y := by
  constructor
  · rintro (⟨hx, hy⟩ | ⟨hy, hx⟩)
    · have pos : 0 < y - x := by grind
      exact ⟨by grind, -x / (y - x), (Rat.lt_div_iff pos).mpr (by rw [Rat.zero_mul]; grind),
        (Rat.div_lt_iff pos).mpr (by rw [Rat.one_mul]; grind), Rat.div_mul_cancel (Rat.ne_of_gt pos)⟩
    · have pos : 0 < x - y := by grind
      refine ⟨by grind, x / (x - y), (Rat.lt_div_iff pos).mpr (by rw [Rat.zero_mul]; grind),
        (Rat.div_lt_iff pos).mpr (by rw [Rat.one_mul]; grind), ?_⟩
      rw [show y - x = -(x - y) by grind, Rat.mul_neg, Rat.div_mul_cancel (Rat.ne_of_gt pos)]
  · rintro ⟨ne, u, hu, lt, eq⟩
    have complement : 0 < 1 - u := by grind
    have other : (1 - u) * (y - x) = y := by
      rw [Rat.sub_eq_add_neg, Rat.add_mul, Rat.one_mul, Rat.neg_mul, eq]
      grind
    by_cases pos : 0 < y - x
    · have a := Rat.mul_pos hu pos
      have b := Rat.mul_pos complement pos
      rw [eq] at a
      rw [other] at b
      grind
    · have neg : y - x < 0 := by grind
      have a := (Rat.mul_neg_iff_of_pos_left hu).mpr neg
      have b := (Rat.mul_neg_iff_of_pos_left complement).mpr neg
      rw [eq] at a
      rw [other] at b
      grind

def graphStraddles (s t : GraphSegment) : Bool :=
  let x := graphSide s t.1
  let y := graphSide s t.2
  decide (x < 0 ∧ 0 < y ∨ y < 0 ∧ 0 < x)

def properCrossing (s t : GraphSegment) : Bool := graphStraddles s t && graphStraddles t s

theorem proper_crossing_exact (s t : GraphSegment) :
    properCrossing s t = true ↔ interiorZero (graphSide s t.1) (graphSide s t.2) ∧
      interiorZero (graphSide t s.1) (graphSide t s.2) := by
  simp only [properCrossing, graphStraddles, Bool.and_eq_true_iff, decide_eq_true_eq, strict_straddle_iff]

-- sin² of the smaller crossing angle, using only rational determinants and dot products.
def crossingAngle (s t : GraphSegment) : Rat :=
  let d := graphSide s t.2 - graphSide s t.1
  let c := graphDot s t
  d * d / (d * d + c * c)

def routeCrossings (pairs : List (GraphSegment × GraphSegment)) : List Rat :=
  (pairs.filter fun p => properCrossing p.1 p.2).map fun p => crossingAngle p.1 p.2

theorem crossing_count_exact (pairs : List (GraphSegment × GraphSegment)) :
    (routeCrossings pairs).length = pairs.countP (fun p => properCrossing p.1 p.2) := by
  rw [routeCrossings, List.length_map, List.countP_eq_length_filter]

private theorem graph_square_positive {x : Rat} (nz : x ≠ 0) : 0 < x * x := by
  by_cases pos : 0 < x
  · exact Rat.mul_pos pos pos
  have neg : 0 < -x := by grind
  simpa only [Rat.neg_mul, Rat.mul_neg, Rat.neg_neg] using Rat.mul_pos neg neg

private theorem graph_ratio_bounds (d c : Rat) (nz : d ≠ 0) :
    0 < d * d / (d * d + c * c) ∧ d * d / (d * d + c * c) ≤ 1 ∧
    (d * d / (d * d + c * c) = 1 ↔ c = 0) := by
  have pos := graph_square_positive nz
  by_cases hc : c = 0
  · subst c
    rw [Rat.mul_zero, Rat.add_zero, Rat.div_def, Rat.mul_inv_cancel _ (Rat.ne_of_gt pos)]
    decide +kernel
  · have side := graph_square_positive hc
    have den : 0 < d * d + c * c := by grind
    have upper : d * d / (d * d + c * c) < 1 := (Rat.div_lt_iff den).mpr (by rw [Rat.one_mul]; grind)
    exact ⟨(Rat.lt_div_iff den).mpr (by rw [Rat.zero_mul]; exact pos), Rat.le_of_lt upper,
      iff_of_false (Rat.ne_of_lt upper) hc⟩

theorem crossing_angle_normalized {s t : GraphSegment} (ok : properCrossing s t = true) :
    0 < crossingAngle s t ∧ crossingAngle s t ≤ 1 ∧ (crossingAngle s t = 1 ↔ graphDot s t = 0) := by
  have ne := ((proper_crossing_exact s t).mp ok).1.1
  exact graph_ratio_bounds (graphSide s t.2 - graphSide s t.1) (graphDot s t) (by grind)

example : routeCrossings [(((0,0),(4,0)), ((2,-1),(2,1))), (((0,0),(4,0)), ((1,-1),(3,1))),
    (((0,0),(4,0)), ((2,-1),(2,0))), (((0,0),(4,0)), ((4,0),(6,2))),
    (((0,0),(4,0)), ((1,0),(3,0)))] = [1, 1 / 2] := by decide +kernel
end

end DesignVerify

/-! ## Browser observations -/

namespace DesignVerify

-- The two CSS boxes are captured before and after Tab. The margin is geometric;
-- this does not infer paint, contrast or occlusion from the outline samples.
def browserFocus (width height x y w h a b u v stroke offset : Rat) : Bool :=
  decide (x = a ∧ y = b ∧ w = u ∧ h = v ∧ 0 < u ∧ 0 < v ∧ 0 < stroke ∧ 0 ≤ offset ∧
    offset + stroke ≤ a ∧ offset + stroke ≤ b ∧
    offset + stroke ≤ width - a - u ∧ offset + stroke ≤ height - b - v)

section
variable {width height x y w h a b u v stroke offset : Rat}

theorem focus_edges_invariant (ok : browserFocus width height x y w h a b u v stroke offset = true) :
    axisGap x a = 0 ∧ axisGap (x + w) (a + u) = 0 ∧
    axisGap y b = 0 ∧ axisGap (y + h) (b + v) = 0 := by
  simp only [browserFocus, decide_eq_true_eq] at ok
  obtain ⟨rfl, rfl, rfl, rfl, _⟩ := ok
  simp only [axisGap, Rat.max_def]
  grind

theorem focus_outline_inside (ok : browserFocus width height x y w h a b u v stroke offset = true)
    {d : Rat} (distance : 0 ≤ d ∧ d ≤ offset + stroke) :
    insideBox width height (x - d) (y - d) (w + d + d) (h + d + d) = true := by
  simp only [browserFocus, insideBox, decide_eq_true_eq] at ok ⊢
  grind

-- Largest combined uniform outsets before these two peer interiors intersect.
def peerClearance (x y w h a b u v : Rat) : Rat :=
  max (max (a - (x + w)) (x - (a + u))) (max (b - (y + h)) (y - (b + v)))

def browserPeers (x y w h a b u v : Rat) : Bool :=
  decide (0 < w ∧ 0 < h ∧ 0 < u ∧ 0 < v ∧ 0 ≤ peerClearance x y w h a b u v)

private theorem outset_le_max (d p q : Rat) : d ≤ max p q ↔ d ≤ p ∨ d ≤ q := by
  rw [Rat.max_def]
  grind

theorem peer_enlargement_exact (ok : browserPeers x y w h a b u v = true) :
    0 ≤ peerClearance x y w h a b u v ∧ ∀ r s : Rat, 0 ≤ r → 0 ≤ s →
      (peerOverlap (x - r) (y - r) (w + r + r) (h + r + r)
        (a - s) (b - s) (u + s + s) (v + s + s) = false ↔
        r + s ≤ peerClearance x y w h a b u v) := by
  simp only [browserPeers, decide_eq_true_eq] at ok
  obtain ⟨hw, hh, hu, hv, room⟩ := ok
  refine ⟨room, ?_⟩
  intro r s hr hs
  simp only [peerOverlap, decide_eq_false_iff_not, peerClearance, outset_le_max]
  grind

end

example : browserFocus 12 12 2 2 8 8 2 2 8 8 1 1 = true ∧
    browserFocus 12 12 2 2 8 8 1 2 8 8 1 0 = false ∧
    browserFocus 12 12 2 2 8 8 2 2 8 8 1 2 = false := by decide +kernel
example : browserPeers 0 0 2 3 2 0 2 3 = true ∧ browserPeers 0 0 2 3 (3 / 2) 0 2 3 = false ∧
    peerClearance 0 0 2 3 4 0 2 3 = 2 := by decide +kernel

-- Interned strings: zero denotes missing text. DOM discovery order may vary;
-- each control's relation lists, including their order, are part of its record.
structure BrowserControl where
  key : Nat
  role : Nat
  name : Nat
  description : Nat
  labels : List Nat
  labelledby : List Nat
  describedby : List Nat
  controls : List Nat
  deriving DecidableEq

def browserControls (approved observed : List BrowserControl) : Bool :=
  decide (approved ≠ [] ∧ (approved.map BrowserControl.key).Nodup ∧ approved.Perm observed) &&
    observed.all fun c => decide (0 < c.role ∧ 0 < c.name ∧ (c.describedby ≠ [] → 0 < c.description))

theorem browser_name_coverage {approved observed : List BrowserControl}
    (ok : browserControls approved observed = true) :
    (observed.map BrowserControl.key).Nodup ∧ ∀ key, key ∈ approved.map BrowserControl.key ↔
      ∃ c ∈ observed, c.key = key ∧ 0 < c.role ∧ 0 < c.name := by
  simp only [browserControls, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq] at ok
  obtain ⟨⟨_, unique, same⟩, valid⟩ := ok
  have keys := same.map BrowserControl.key
  refine ⟨keys.nodup unique, ?_⟩
  intro key
  rw [keys.mem_iff]
  constructor
  · intro member
    obtain ⟨c, seen, eq⟩ := List.mem_map.mp member
    exact ⟨c, seen, eq, (valid c seen).1, (valid c seen).2.1⟩
  · rintro ⟨c, seen, eq, _⟩
    exact List.mem_map.mpr ⟨c, seen, eq⟩

-- Looking up a planned control in discovery order recovers the full record,
-- not just a name match or the existence of an edge to some label.
theorem browser_relations_exact {approved observed : List BrowserControl}
    (ok : browserControls approved observed = true) {c : BrowserControl} (planned : c ∈ approved) :
    observed.find? (fun row => decide (row.key = c.key)) = some c ∧
    0 < c.name ∧ (c.describedby ≠ [] → 0 < c.description) := by
  simp only [browserControls, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq] at ok
  obtain ⟨⟨_, unique, same⟩, valid⟩ := ok
  have seen := same.mem_iff.mp planned
  have ids := (same.map BrowserControl.key).nodup unique
  refine ⟨?_, (valid c seen).2⟩
  clear same valid
  induction observed with
  | nil => cases seen
  | cons head tail ih =>
    rw [List.map_cons, List.nodup_cons] at ids
    rcases List.mem_cons.mp seen with eq | later
    · subst c; simp
    · have ne : head.key ≠ c.key := fun eq => ids.1 (List.mem_map.mpr ⟨c, later, eq.symm⟩)
      simp [ne, ih later ids.2]

private def browserField : BrowserControl := ⟨1, 2, 3, 4, [5], [], [6, 7], []⟩
example : browserControls [browserField] [browserField] = true ∧
    browserControls [browserField] [{browserField with describedby := [7, 6]}] = false ∧
    browserControls [browserField] [] = false := by decide +kernel

-- Use discovered keyboard targets, not all controls (which can include disabled ones).
def browserTabPlan (approved discovered reached : List Nat) : Bool :=
  decide (approved ≠ [] ∧ approved.Nodup ∧ approved.Perm discovered ∧ approved = reached)

theorem browser_tab_coverage {approved discovered reached : List Nat}
    (ok : browserTabPlan approved discovered reached = true) :
    reached = approved ∧ reached.Nodup ∧
      ∀ key, key ∈ discovered ↔ ∃ step, tabStop reached 0 step false = some key := by
  simp only [browserTabPlan, decide_eq_true_eq] at ok
  obtain ⟨_, unique, keys, same⟩ := ok
  rw [← same]
  refine ⟨rfl, unique, ?_⟩
  intro key
  rw [← keys.mem_iff]
  simpa [tabStop] using (show key ∈ approved ↔ ∃ i, approved[i]? = some key from List.mem_iff_getElem?)

example : browserTabPlan [2, 1] [1, 2] [2, 1] = true ∧
    browserTabPlan [2, 1] [1, 2] [1, 2] = false ∧ browserTabPlan [2] [2, 1] [2] = false := by decide +kernel

end DesignVerify

/-! ## Approved projections -/

namespace DesignVerify

-- Ordinals identify records within a sample; the checker does not authenticate their origin.
def projectionOK (source hidden visible : List Nat) : Bool :=
  decide (source ≠ [] ∧ source.Nodup ∧ source.Perm (visible ++ hidden))

theorem projection_exact {source hidden visible : List Nat}
    (ok : projectionOK source hidden visible = true) :
    source ≠ [] ∧ source.Nodup ∧ (visible ++ hidden).Nodup ∧
    (∀ i, i ∈ source ↔ i ∈ visible ∨ i ∈ hidden) ∧
    (∀ i, i ∈ visible ↔ i ∈ source ∧ i ∉ hidden) := by
  simp only [projectionOK, decide_eq_true_eq] at ok
  obtain ⟨ne, unique, same⟩ := ok
  have once := same.nodup unique
  have apart := (List.nodup_append.mp once).2.2
  have accounts (i : Nat) : i ∈ source ↔ i ∈ visible ∨ i ∈ hidden :=
    same.mem_iff.trans List.mem_append
  refine ⟨ne, unique, once, accounts, ?_⟩
  intro i
  rw [accounts i]
  exact ⟨fun h => ⟨Or.inl h, fun hh => apart i h i hh rfl⟩, fun h => h.1.resolve_right h.2⟩

-- Only the common records constrain order. A single survivor cannot witness it.
def sharedOrderOK (before after : List Nat) : Bool :=
  let shared := before.filter fun i => decide (i ∈ after)
  decide (before.Nodup ∧ after.Nodup ∧ 2 ≤ shared.length ∧
    shared = after.filter fun i => decide (i ∈ before))

theorem shared_order_exact {before after : List Nat} (ok : sharedOrderOK before after = true) :
    before.Nodup ∧ after.Nodup ∧ 2 ≤ (before.filter fun i => decide (i ∈ after)).length ∧
    ∀ xs : List Nat, (∀ i ∈ xs, i ∈ before ∧ i ∈ after) →
      (xs.Sublist before ↔ xs.Sublist after) := by
  simp only [sharedOrderOK, decide_eq_true_eq] at ok
  obtain ⟨prior, current, n, same⟩ := ok
  refine ⟨prior, current, n, ?_⟩
  intro xs shared
  have project (ys pool : List Nat) (inside : ∀ i ∈ xs, i ∈ pool) :
      xs.Sublist (ys.filter fun i => decide (i ∈ pool)) ↔ xs.Sublist ys := by
    refine ⟨fun h => h.trans List.filter_sublist, fun h => ?_⟩
    have stable : (xs.filter fun i => decide (i ∈ pool)) = xs :=
      List.filter_eq_self.mpr fun i hi => decide_eq_true (inside i hi)
    have sub := h.filter (fun i => decide (i ∈ pool))
    rwa [stable] at sub
  have first := project before after (fun i hi => (shared i hi).2)
  rw [same] at first
  exact first.symm.trans (project after before (fun i hi => (shared i hi).1))

def bulkPartitionOK (affected success skipped failed retry : List Nat) : Bool :=
  projectionOK affected failed (success ++ skipped) &&
    (decide retry.Nodup && retry.all fun i => decide (i ∈ failed))

theorem bulk_partition_exact {affected success skipped failed retry : List Nat}
    (ok : bulkPartitionOK affected success skipped failed retry = true) :
    affected ≠ [] ∧ affected.Nodup ∧ ((success ++ skipped) ++ failed).Nodup ∧ retry.Nodup ∧
    (∀ i, i ∈ affected ↔ i ∈ success ∨ i ∈ skipped ∨ i ∈ failed) ∧
    (∀ i ∈ retry, i ∈ failed ∧ i ∉ success ∧ i ∉ skipped) := by
  simp only [bulkPartitionOK, Bool.and_eq_true_iff, List.all_eq_true, decide_eq_true_eq] at ok
  obtain ⟨part, retries, allowed⟩ := ok
  obtain ⟨ne, unique, once, accounts, nonfailed⟩ := projection_exact part
  refine ⟨ne, unique, once, retries, ?_, ?_⟩
  · simpa only [List.mem_append, or_assoc] using accounts
  · intro i hi
    have failedID := allowed i hi
    have absent : i ∉ success ++ skipped := fun h => ((nonfailed i).mp h).2 failedID
    exact ⟨failedID, fun h => absent (List.mem_append_left _ h), fun h => absent (List.mem_append_right _ h)⟩

def preservationOK (before : List (Nat × Nat)) (keep omitKeys : List Nat) (after : List (Nat × Nat)) : Bool :=
  projectionOK (before.map Prod.fst) omitKeys keep &&
    decide ((before.filter fun p => decide (p.1 ∈ keep)).Perm after)

theorem preservation_exact {before after : List (Nat × Nat)} {keep omitKeys : List Nat}
    (ok : preservationOK before keep omitKeys after = true) :
    before.map Prod.fst ≠ [] ∧ (before.map Prod.fst).Nodup ∧ (keep ++ omitKeys).Nodup ∧
    (after.map Prod.fst).Nodup ∧
    (∀ k, k ∈ before.map Prod.fst ↔ k ∈ keep ∨ k ∈ omitKeys) ∧
    (∀ k v, (k, v) ∈ after ↔ (k, v) ∈ before ∧ k ∈ keep) ∧
    (∀ k ∈ omitKeys, k ∉ after.map Prod.fst) := by
  simp only [preservationOK, Bool.and_eq_true_iff, decide_eq_true_eq] at ok
  obtain ⟨ne, unique, plan, accounts, kept⟩ := projection_exact ok.1
  have pairs (k v : Nat) : (k, v) ∈ after ↔ (k, v) ∈ before ∧ k ∈ keep := by
    rw [← ok.2.mem_iff]
    simp only [List.mem_filter, decide_eq_true_eq]
  refine ⟨ne, unique, plan, ?_, accounts, pairs, ?_⟩
  · apply (List.Perm.map Prod.fst ok.2).nodup
    exact (List.Sublist.map Prod.fst List.filter_sublist).nodup unique
  · intro k omitted present
    obtain ⟨p, found, eq⟩ := List.mem_map.mp present
    have marked := ((pairs p.1 p.2).mp found).2
    exact ((kept p.1).mp marked).2 (eq.symm ▸ omitted)

example : projectionOK [1,2,3] [2] [3,1] = true ∧ projectionOK [1] [1] [] = true ∧
    projectionOK [1,2] [] [1,1] = false ∧ projectionOK [] [] [] = false := by decide +kernel
example : sharedOrderOK [1,2,3] [4,1,3] = true ∧ sharedOrderOK [1,2,3] [3,1] = false ∧
    sharedOrderOK [1,2] [1,3] = false ∧ sharedOrderOK [1,2] [1,1,2] = false := by decide +kernel
example : bulkPartitionOK [1,2,3] [1] [2] [3] [3] = true ∧
    bulkPartitionOK [1,2] [1] [] [2] [1] = false ∧
    bulkPartitionOK [1,2] [1] [1] [] [] = false := by decide +kernel
example : preservationOK [(0,2),(1,3)] [0] [1] [(0,2)] = true ∧
    preservationOK [(0,2)] [] [0] [] = true ∧ preservationOK [(0,2)] [] [0] [(0,2)] = false ∧
    preservationOK [(0,2)] [0] [] [(0,3)] = false := by decide +kernel

end DesignVerify

/-! ## Ordered and numeric observations -/

namespace DesignVerify

-- Each triple records a source state, an event and a destination state.
abbrev TraceStep := Nat × Nat × Nat

private def traceFrom (edges : List TraceStep) (src dst : Nat) : List Nat → List TraceStep → Bool
  | [], [] => decide (src = dst)
  | e :: es, r :: rs => decide (src = r.1 ∧ e = r.2.1 ∧ r ∈ edges) &&
      traceFrom edges r.2.2 dst es rs
  | _, _ => false

-- The two lists describe the same sequence of states, including both endpoints.
private theorem trace_from_exact (edges : List TraceStep) (src dst : Nat)
    (events : List Nat) (steps : List TraceStep) :
    traceFrom edges src dst events steps = true ↔ events = steps.map (fun r => r.2.1) ∧
      src :: steps.map (fun r => r.2.2) = steps.map Prod.fst ++ [dst] ∧
      ∀ r ∈ steps, r ∈ edges := by
  induction steps generalizing src events with
  | nil => cases events <;> simp [traceFrom]
  | cons r rs ih =>
    cases events with
    | nil => simp [traceFrom]
    | cons e es =>
      simp only [traceFrom, Bool.and_eq_true, decide_eq_true_eq, ih, List.map_cons,
        List.cons_append, List.cons.injEq, List.forall_mem_cons]
      constructor
      · rintro ⟨⟨first, event, member⟩, order, chain, allowed⟩
        exact ⟨⟨event, order⟩, ⟨first, chain⟩, member, allowed⟩
      · rintro ⟨⟨event, order⟩, ⟨first, chain⟩, member, allowed⟩
        exact ⟨⟨first, event, member⟩, order, chain, allowed⟩

def traceStepsOK (edges : List TraceStep) (src dst : Nat) (events : List Nat)
    (steps : List TraceStep) : Bool :=
  decide (steps ≠ []) && traceFrom edges src dst events steps

theorem trace_steps_sound (edges : List TraceStep) (src dst : Nat) (events : List Nat)
    (steps : List TraceStep) :
    traceStepsOK edges src dst events steps = true ↔ steps ≠ [] ∧
      events = steps.map (fun r => r.2.1) ∧
      src :: steps.map (fun r => r.2.2) = steps.map Prod.fst ++ [dst] ∧
      ∀ r ∈ steps, r ∈ edges := by
  rw [traceStepsOK, Bool.and_eq_true, decide_eq_true_eq, trace_from_exact]

example : traceStepsOK [(0,4,0), (0,5,1)] 0 1 [4,4,5] [(0,4,0), (0,4,0), (0,5,1)] = true :=
  by decide +kernel
example : traceStepsOK [(0,4,1), (2,5,3)] 0 3 [4,5] [(0,4,1), (2,5,3)] = false := by decide +kernel
example : traceStepsOK [(0,4,1)] 0 1 [5] [(0,5,1)] = false := by decide +kernel
example : traceStepsOK [] 0 0 [] [] = false := by decide +kernel

-- Equal code points share a token. The segmentation itself is supplied, not inferred.
def clusterEditOK (text bounds : List Nat) (start stop : Nat) (result : List Nat) : Bool :=
  let spans := bounds.zip bounds.tail
  decide (bounds.head? = some 0 ∧ bounds.getLast? = some text.length ∧ (start, stop) ∈ spans) &&
    spans.all (fun p => decide (p.1 < p.2 ∧ p.2 ≤ text.length)) &&
    decide (result = text.take start ++ text.drop stop)

theorem cluster_edit_exact (text bounds : List Nat) (start stop : Nat) (result : List Nat) :
    clusterEditOK text bounds start stop result = true ↔
      bounds.head? = some 0 ∧ bounds.getLast? = some text.length ∧
      (start, stop) ∈ bounds.zip bounds.tail ∧
      (∀ p ∈ bounds.zip bounds.tail, p.1 < p.2 ∧ p.2 ≤ text.length) ∧
      ∃ left removed right : List Nat, text = left ++ (removed ++ right) ∧
        start = left.length ∧ stop = left.length + removed.length ∧
        removed ≠ [] ∧ result = left ++ right := by
  simp only [clusterEditOK, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq, and_assoc]
  constructor
  · rintro ⟨first, last, adjacent, valid, output⟩
    have span : start < stop ∧ stop ≤ text.length := valid (start, stop) adjacent
    have leftLen : (text.take start).length = start :=
      List.length_take_of_le (Nat.le_trans (Nat.le_of_lt span.1) span.2)
    have removedLen : ((text.drop start).take (stop - start)).length = stop - start := by
      apply List.length_take_of_le
      rw [List.length_drop]
      exact Nat.sub_le_sub_right span.2 start
    refine ⟨first, last, adjacent, valid, text.take start, (text.drop start).take (stop - start),
      text.drop stop, ?_, leftLen.symm, ?_, ?_, output⟩
    · have split := List.take_append_drop (stop - start) (text.drop start)
      rw [List.drop_drop, Nat.add_sub_of_le (Nat.le_of_lt span.1)] at split
      rw [split, List.take_append_drop]
    · rw [leftLen, removedLen, Nat.add_sub_of_le (Nat.le_of_lt span.1)]
    · rw [← List.length_pos_iff, removedLen]
      exact Nat.sub_pos_of_lt span.1
  · rintro ⟨first, last, adjacent, valid, left, removed, right, rfl, rfl, rfl, _, rfl⟩
    refine ⟨first, last, adjacent, valid, ?_⟩
    rw [List.take_left, ← List.drop_drop, List.drop_left, List.drop_left]

example : clusterEditOK [1,2,3,4] [0,1,3,4] 1 3 [1,4] = true := by decide +kernel
example : clusterEditOK [1,2,3,4] [0,1,3,4] 1 2 [1,3,4] = false := by decide +kernel
example : clusterEditOK [1,2,3,4] [0,1,3,4] 1 3 [1,3,4] = false := by decide +kernel
example : clusterEditOK [1,2] [0,1,1,2] 0 1 [2] = false := by decide +kernel

def sampleRangeOK (lo hi : Rat) (values : List Rat) : Bool :=
  decide (values ≠ []) && values.all (withinBounds (lo, hi))

theorem sample_range_exact (lo hi : Rat) (values : List Rat) :
    sampleRangeOK lo hi values = true ↔
      values ≠ [] ∧ lo ≤ hi ∧ ∀ x ∈ values, lo ≤ x ∧ x ≤ hi := by
  simp only [sampleRangeOK, Bool.and_eq_true, List.all_eq_true, withinBounds, decide_eq_true_eq]
  constructor
  · rintro ⟨ne, inside⟩
    obtain ⟨x, hx⟩ := List.exists_mem_of_ne_nil values ne
    exact ⟨ne, Rat.le_trans (inside x hx).1 (inside x hx).2, inside⟩
  · exact fun h => ⟨h.1, h.2.2⟩

example : sampleRangeOK (-1) 2 [-1,0,2] = true := by decide +kernel
example : sampleRangeOK 0 2 [0,5 / 2,2] = false := by decide +kernel
example : sampleRangeOK 0 2 [] = false := by decide +kernel

def scaleOK (factor : Rat) (source marks : List Rat) : Bool :=
  decide (source ≠ [] ∧ 0 < factor ∧ marks = source.map (· * factor))

theorem scale_exact (factor : Rat) (source marks : List Rat) :
    scaleOK factor source marks = true ↔ source ≠ [] ∧ 0 < factor ∧
      marks.length = source.length ∧
      (∀ i : Nat, marks[i]? = (source[i]?).map (· * factor)) ∧
      (∀ i : Nat, marks[i]? = some 0 ↔ source[i]? = some 0) := by
  rw [scaleOK, decide_eq_true_eq]
  constructor
  · rintro ⟨ne, positive, rfl⟩
    refine ⟨ne, positive, List.length_map _, fun _ => List.getElem?_map, ?_⟩
    intro i
    rw [List.getElem?_map]
    cases source[i]? with
    | none => rfl
    | some x =>
      simp only [Option.map_some, Option.some.injEq, Rat.mul_eq_zero]
      exact or_iff_left (Rat.ne_of_lt positive).symm
  · rintro ⟨ne, positive, _, indexed, _⟩
    refine ⟨ne, positive, List.ext_getElem? ?_⟩
    intro i
    rw [List.getElem?_map]
    exact indexed i

example : scaleOK (3 / 2) [-2,0,2] [-3,0,3] = true := by decide +kernel
example : scaleOK 2 [0,1] [1,2] = false := by decide +kernel
example : scaleOK 2 [0,1] [0] = false := by decide +kernel
example : scaleOK 0 [1] [0] = false := by decide +kernel

end DesignVerify

/-! ## Experiment accounting -/

namespace DesignVerify

-- Group by participant. A trial key pairs an attempt ID with its approved
-- answer; responses use the same answer ordinals, with none for an omission.
abbrev TrialRoster := List (Nat × List (Nat × Nat))
abbrev TrialAnswer := (Nat × Nat) × Option Nat
abbrev TrialSample := List (Nat × List TrialAnswer)

private def trialRates (hits attempts successes people : Nat) (minimum personMinimum : Rat) : Option Bool :=
  match share hits attempts, share successes people with
  | some a, some p => some (decide (minimum ≤ a ∧ personMinimum ≤ p))
  | _, _ => none

private theorem trial_rates_exact (hits attempts successes people : Nat) (minimum personMinimum : Rat)
    (passed : Bool) : trialRates hits attempts successes people minimum personMinimum = some passed ↔
      (0 < attempts ∧ hits ≤ attempts) ∧ (0 < people ∧ successes ≤ people) ∧
      (passed = true ↔ minimum ≤ (hits : Rat) / attempts ∧ personMinimum ≤ (successes : Rat) / people) := by
  by_cases ha : 0 < attempts ∧ hits ≤ attempts <;>
    by_cases hp : 0 < people ∧ successes ≤ people <;>
    cases passed <;> simp [trialRates, share, ha, hp]

-- None means inconsistent accounting, not a below-target study. Protocol
-- approval, truth of the supplied answers and Wilson precision are external.
def trialAccounting (approved : TrialRoster) (observed : TrialSample)
    (hits attempts successes people minAttempts minPeople : Nat) (minimum personMinimum : Rat) : Option Bool :=
  let rows := observed.flatMap Prod.snd
  let hit := fun r : TrialAnswer => r.2 == some r.1.2
  let aligned := fun (a : Nat × List (Nat × Nat)) (b : Nat × List TrialAnswer) =>
    decide (a.2 ≠ []) && a.2 == b.2.map Prod.fst
  if scanRows Prod.fst Prod.fst aligned 0 approved observed = true ∧
      partitionOK ((approved.flatMap Prod.snd).map Prod.fst) (rows.map fun r => r.1.1) = true ∧
      hits = rows.countP hit ∧ attempts = rows.length ∧
      successes = observed.countP (fun g => g.2.all hit) ∧ people = observed.length ∧
      0 < minPeople ∧ minPeople ≤ minAttempts ∧ minAttempts ≤ attempts ∧ minPeople ≤ people ∧
      0 < minimum ∧ minimum ≤ 1 ∧ 0 < personMinimum ∧ personMinimum ≤ 1 then
    trialRates hits attempts successes people minimum personMinimum
  else none

private theorem trial_guard_iff (valid : Prop) [Decidable valid] (result : Option Bool) (passed : Bool) :
    (if valid then result else none) = some passed ↔ valid ∧ result = some passed := by
  by_cases h : valid <;> simp [h]

private theorem trial_people_count (observed : TrialSample) :
    observed.countP (fun g => g.2.all fun r => r.2 == some r.1.2) =
      (observed.filter fun g => decide (∀ r ∈ g.2, r.2 = some r.1.2)).length := by
  rw [← List.countP_eq_length_filter]
  apply List.countP_congr
  intro g _
  simp

theorem trial_accounting_exact (approved : TrialRoster) (observed : TrialSample)
    (hits attempts successes people minAttempts minPeople : Nat) (minimum personMinimum : Rat) (passed : Bool) :
    let rows := observed.flatMap Prod.snd
    let ids := (approved.flatMap Prod.snd).map Prod.fst
    trialAccounting approved observed hits attempts successes people minAttempts minPeople
      minimum personMinimum = some passed ↔
    (approved.map Prod.fst).Pairwise (· < ·) ∧ approved.map Prod.fst = observed.map Prod.fst ∧
    (∀ g ∈ approved.zip observed, g.1.2 ≠ [] ∧ g.1.2 = g.2.2.map Prod.fst) ∧
    ids ≠ [] ∧ ids.Pairwise (· < ·) ∧ ids = rows.map (fun r => r.1.1) ∧
    hits = (rows.filter fun r => r.2 == some r.1.2).length ∧ attempts = rows.length ∧
    successes = (observed.filter fun g => decide (∀ r ∈ g.2, r.2 = some r.1.2)).length ∧
    people = observed.length ∧
    0 < minPeople ∧ minPeople ≤ minAttempts ∧ minAttempts ≤ attempts ∧ minPeople ≤ people ∧
    0 < minimum ∧ minimum ≤ 1 ∧ 0 < personMinimum ∧ personMinimum ≤ 1 ∧
    0 < attempts ∧ hits ≤ attempts ∧ 0 < people ∧ successes ≤ people ∧
    (passed = true ↔ minimum ≤ (hits : Rat) / attempts ∧ personMinimum ≤ (successes : Rat) / people) := by
  simp only [trialAccounting, trial_guard_iff, trial_people_count]
  simp [scan_rows_iff, partition_exact, List.countP_eq_length_filter, trial_rates_exact, and_assoc]

theorem trial_null_misses (observed : TrialSample) (key : Nat × Nat)
    (included : (key, none) ∈ observed.flatMap Prod.snd) :
    ((observed.flatMap Prod.snd).filter fun r => r.2 == some r.1.2).length < (observed.flatMap Prod.snd).length ∧
    (observed.filter fun g => decide (∀ r ∈ g.2, r.2 = some r.1.2)).length < observed.length := by
  constructor
  · refine Nat.lt_of_le_of_ne (List.length_filter_le _ _) ?_
    intro eq
    have h := List.length_filter_eq_length_iff.mp eq (key, none) included
    cases h
  · obtain ⟨g, member, reported⟩ := List.mem_flatMap.mp included
    refine Nat.lt_of_le_of_ne (List.length_filter_le _ _) ?_
    intro eq
    have h := of_decide_eq_true (List.length_filter_eq_length_iff.mp eq g member)
    cases h (key, none) reported

private def trialRosterExample : TrialRoster := [(0, [(0, 1), (1, 1)]), (1, [(2, 0)])]
private def trialSampleExample : TrialSample :=
  [(0, [((0, 1), some 1), ((1, 1), none)]), (1, [((2, 0), some 0)])]

example : trialAccounting trialRosterExample trialSampleExample 2 3 1 2 3 2 (2/3) (1/2) = some true ∧
    trialAccounting trialRosterExample trialSampleExample 2 3 1 2 3 2 (2/3) (3/4) = some false ∧
    trialAccounting trialRosterExample trialSampleExample 2 3 2 2 3 2 (2/3) (1/2) = none := by decide +kernel
example : trialAccounting [] [] 0 0 0 0 1 1 1 1 = none ∧
    trialAccounting [(0, [(0, 1)])] [(1, [((0, 1), some 1)])] 1 1 1 1 1 1 1 1 = none ∧
    trialAccounting [(0, [(0, 1)]), (1, [(0, 1)])] [(0, [((0, 1), some 1)]), (1, [((0, 1), some 1)])]
      2 2 2 2 2 2 1 1 = none := by decide +kernel

end DesignVerify

namespace DesignVerify

open Lean

-- Walk local bodies, including private helpers, stopping at the first indexed
-- theorem on each path. Imported constants are absent from this module's map.
private def proofDependencies (decls : PHashMap Name ConstantInfo) (indexed : NameSet)
    (root : TheoremVal) : Array String := Id.run do
  let mut seen : NameSet := {root.name}
  let mut pending := [root.value]
  let mut deps : Array String := #[]
  while let body :: rest := pending do
    pending := rest
    for name in body.getUsedConstants do
      if seen.contains name then continue
      let some info := decls.find? name | continue
      seen := seen.insert name
      if indexed.contains name then
        deps := deps.push name.getString!
      else if let some value := info.value? (allowOpaque := true) then
        pending := value :: pending
  return deps

-- The hand-written `example`s above are elaboration tests, not retained claims.
-- Audit this module's kernel declarations, including private helpers and unused
-- axioms. The CLI adds GeneratedChecks.c0, c1, ... only to its stdin module.
private def auditProofs (expected : Nat) (linked : List Name := []) : Elab.Command.CommandElabM Unit := do
  let decls := (← getEnv).checked.get.constants.map₂
  for name in [`DesignVerify.must_pass, `DesignVerify.mandatory_pass, `DesignVerify.missing_blocks,
      `DesignVerify.style_change_only, `DesignVerify.brief_blockers, `DesignVerify.should_pass,
      `DesignVerify.share_excess, `DesignVerify.contrast_product, `DesignVerify.grid_quarters,
      `DesignVerify.undo_exact, `DesignVerify.universal_active, `DesignVerify.share_bounds, `DesignVerify.share_empty,
      `DesignVerify.equal_spacing_optimal, `DesignVerify.contrast_black_or_white,
      `DesignVerify.grid_integral, `DesignVerify.undo_independent, `DesignVerify.undo_conflict,
      `DesignVerify.partition_exact, `DesignVerify.covers_exact, `DesignVerify.covers_sufficient,
      `DesignVerify.covers_level_policy, `DesignVerify.covers_valid_observations,
      `DesignVerify.covers_all_passed] do
    unless (decls.find? name).any (·.isTheorem) do
      throwError "missing required theorem {name}"
  for i in [:expected] do
    let name := Name.str `GeneratedChecks s!"c{i}"
    let some (.thmInfo cert) := decls.find? name
      | throwError "missing generated certificate theorem {name}"
    unless cert.levelParams.isEmpty && cert.type.consumeMData.isAppOfArity ``Eq 3 do
      throwError "expected a closed equality for {name}"
  let mut checked := 0
  for (name, _) in decls do
    if name.getPrefix == `GeneratedChecks then
      checked := checked + 1
    for ax in ← collectAxioms name do
      unless [`propext, `Classical.choice, `Quot.sound].contains ax do
        throwError "{name} depends on unapproved axiom {ax}"
  unless checked == expected do
    throwError "expected {expected} generated certificates, found {checked}"
  let indexed := NameSet.ofList linked
  let mut graph : Array (String × Array String) := #[]
  for name in linked do
    let some (.thmInfo proof) := decls.find? name
      | throwError "missing required theorem {name}"
    graph := graph.push (name.getString!, proofDependencies decls indexed proof)
  if expected == 0 then
    logInfo "DesignVerify: module audit complete"
  else
    logInfo m!"DesignVerify: dependencies {(toJson graph).compress}"
    logInfo m!"DesignVerify: parity audit complete (certificates: {checked})"

run_cmd auditProofs 0

end DesignVerify
