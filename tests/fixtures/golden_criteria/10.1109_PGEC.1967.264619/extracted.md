---
title: "A Note on State Minimization of Asynchronous Sequential Functions"
doi: "10.1109/pgec.1967.264619"
source: "ieee_pdf"
has_fulltext: true
content_kind: "fulltext"
has_abstract: false
token_estimate: 6433
---

# A Note on State Minimization of Asynchronous Sequential Functions

94 IEEE TRANSACTIONS ON ELECTRONIC COMPUTERS FEBRUARY



A Note on State Minimization of Asynchronous S(p, i) is the eventual stable state that results from applying
Sequential Functions input i to the present state p and waiting for a finite time until a
stable state is reached. The assumption is made here that such an
M. C. PAULL, ASSOCIATE MEMBER, IEEE, AND eventual stable state always exists.
G. WALDBAUM, MEMBER, IEEE 0,s(p, i) is the finite output sequence that results from applying



Abstract-A procedure is described for minimizing the number Sinput <sup>i</sup> <sup>to</sup> the present state <sup>p</sup> <sup>up</sup> <sup>to</sup> <sup>and</sup> <sup>including</sup> <sup>the</sup> <sup>time</sup> <sup>when</sup>



of states in an asynchronous sequential function when the restriction



S



exists that the input cannot change while the sequential function is os(P, i) = i0(p, i),O(N(p, i), i), -, (S(p, i), i).
in an unstable state. Furthermore, a procedure is described for mini- Let x be a finite output sequence whose individual members are
mizing the number of states in a sequential function when the restric- from the distinct set of outputs {14, 0, -, 1 <sup>}</sup> <sup>and</sup> <sup>the</sup> <sup>don't</sup> <sup>care</sup>
tion also exists that each output can change at most once during the output d. Then C(x) is constructed as follows: For each i, replace
time required for a transition from one stable state to another. each consecutive subsequence of two or more appearances of the
Many restrictions upon the operation of a sequential circuit can outpututilf, in tex by eone appearance of the output 4i. Repeat this
be represented in a state table by means of "don't care" entries. For process1r anyi( u thaheearet nonsubsequencesarer notof 4f,diminished.)of length greaterTresultthan
example,the next stateif inputandi outputcannot entriesoccur whilein thethestatecircuittableiscorrespondingin state P, thento isi C(X).For example,

input i and state p are don't cares. On the other hand, several re- x <sup>=</sup> 0, 0, 0, 1, 1, 0, 0 C(x) = 0, 1, 0
strictions upon the operation of a sequential circuit cannot be repre- x =0, 0, d, d, 1, 1 C(x) <sup>=</sup> 0, d, d, 1.
sented by don't care entries in a state table. In these cases, the exist- Two output sequences, qs(a, i) and 4s(b, i) are equivalent, syming state minimization procedures [I]-[31 do not always find the bolized by
optimal solution since they can handle only restrictions representable
by don't cares. Oss(a, i) -s4(b,- i), if C(Os(a, i)) = C(4s(b, i)).



i



-s4(b,- i), if C(Os(a, i)) = C(4s(b, i)).



RESTRICTION Rl For example,



One such restriction is described in reference [4]. Another that is 0,0,0,1,1, <sup>0 0</sup> <sup>-</sup> 0,1, 0 -0,0,1,



0



applicable only to asynchronous sequential functions, functions where 00, 11, 01 <sup>-</sup> 00, 00, 11, 01, 01
the inputs are assumed to be levels as opposed to pulses, is: 0, 0, d, 1, 1 0O, d, 1, 1 0O, d, 1



Rl. The input cannot change while the sequential function is in 0, 0, d, d,, 1 no 0, d, 1, 1.
an "unstable" total state. (A total state consists of a present Let y be an output sequence, possibly containing don't cares. Let
state and an input. An unstable total state occurs when a Q(y) be the set of all output sequences each of which is obtained by
circuit's next state is different from its present state for a substituting a distinct permutation of output values for all the don't
particular input.) cares in y. For example,



McCluskey [5] has defined the operation of an asynchronous sequen- y = 00, d, 00 Q(y) = 00, 00, 00 and 00, 01, 00
tial function restricted by RI as the "fundamental mode." and 00, 10, 00 and 00, 11, 00
The existing state minimization procedures work under the as- y = 0, d, 1, d Q(y) = 0, 0,1, 0 and 0, 0, 1, 1
sumption that the inputs to a sequential circuit can change in any and <sup>0</sup> 11 <sup>0</sup> <sup>and</sup> <sup>0</sup> 1 <sup>I</sup>

and 0, 1,1, 0 and 0,



sumption that the inputs to a sequential circuit can change in any

total state. As a result, these methods cannot generally accommodate and 0, 1,1, 0 and 0,,1,1
RI, although there is no possibility of violating Rl if each transition Two output sequences, 4s(a, i) and Os(b, i), are compatible, syminvolves at most one unstable total state (e.g., in Fig. 1, such a transi- bolized by 4s(a, i) <sup>a</sup> fs(b, i), if and only if there is a member of
tion occurs from state B to state Cfor input 13). However, if there are Q(os(a, <sup>i)) =</sup> <sup>a</sup> <sup>and</sup> <sup>a member</sup> <sup>of</sup> Q(Qs(b, <sup>i)) = 3</sup> such that <sup>a</sup> is equivatransitions which involve more than one unstable total state, Rl lent to, (i.e., a'-). For example,
becomes meaningful and the existing state minimization methods 0, 1, 0 0, d, <sup>0</sup>
failin Fig.to take1. If theadvantagesequentialof it.functionAn exampleis in stateof such A anda transition the inputis changesshown 0,' d,' <sup>0</sup> d,d ' 1,1, 0, 0
;
from I2 to I3, then if restriction RI is in force, the function must 00, 11, II, <sup>00</sup> 00, d, 00

z
undergo transitions from A to B to C before the input can change 00, d, 00 d, 11, 00.
from 13.

A rote application of the state minimization procedures [1]-[3] INCLUDING Rl IN THE MINIMIZATION PROCEDURE
to the state table in Fig. 1 gives the impression that the number of Advantage may be taken of Rl in a minimization procedure by
states in this table is already minimal. On the other hand, we shall redefining the notion of "compatible states" [2 ], [3]. To include RI,
see that we can make use of restriction Rl to reduce this state table
we define two states, a and b, as being compatible if for every input i,
to one containing three states. 4s(a, i) a-4,s(b, i) and the state S(a, i) is compatible with S(b, i). This



we define two states, a and b, as being compatible if for every input i,
to oneBeforecontainingsuggestingthreeanystates.solution to this problem, we need a few definition4s(a, i) a-4,s(b,formsi)aandbasistheforstatefindingS(a,compatiblei) is compatiblestates. withTheS(b,remainderi). This

definitions.dfntions.*' eitonfrsabssfrfnigcmailsttsThreadr
of the minimizing procedure may be taken from reference [2] or [3].
DEFINITIONS This seems a sufficiently straightforward technique so that a formal

N(P, i N(p,i)iS the inexthenextstas **t** ahaIIIIt **t** e tha **re** slt **s** fmrom a ying p t proof is not necessary.
pplyng iputFor example, consider states A and B in Fig. 1. They are compresent state p. N(P, iD) appears as the next state entry in the state patible since
table corresponding to present state p and input i.



4(p, i) is the immediate output that results from applying input i S(A, I1) = S(B, I1) = D
to present state p.,p(p, i) appears as the output entry in the state S(A, 12) = A, S(B, 12) = B
table corresponding to present state p and input i. S(A, 13) = S(B, 13) =C
Manuscript received April 21, 1966; revised October 4, 2966. 4s(A, I1) = 1, 1, 0 4uf(B, <sup>Is)</sup> =1, <sup>0</sup>
M. C. Pauli is with the David Sarnoff Research Lab., R.C.A., Princeton, N. J. FS5(A, <sup>12)</sup> <sup>=</sup> <sup>0</sup> ~ ckS(B, 12) = 0
G. Waidhaum is with the T. J. Watson Research Center, IBM, Yorktown {,3A, 3,1 I,)s1,d
Heights, N. Y. He was formerly with the Bell Telephone Labs., Holmdel, N. J. F J=XI S( J,d



Authorized licensed use limited to: Peking University. Downloaded on November 29,2026 at 07:21:25 UTC from IEEE Xplore. Restrictions apply.


1967 SHORT NOTES 95


I IJ | I~2 13 21

A C;i,1 B, 1 A B,OO A,OO

B D,1 (X,O C,I1 B C,OO

C D,1 (,1 C D,01
CCO <sup>d</sup>

D ©°(X),:1 C,O D E,ll


d = don't care E (,11

Fig. 1. State table for an asynchronous sequential circuit. Entries represent next Fig. 2. State table for an asynchronous sequential circuit that has flashing outputs.
state and output for present state-input combinations.


Furthermore, since the compatibility of states A and B does not
imply the compatibility of any other pair of states, A and B can be 1 2 3
merged together to form a three-state state table equivalent to the
one shown in Fig. 1. A OI <sup>0</sup> `-), <sup>O</sup> B, d



RESTRICTION R2 B I (B- 1 ( C,J d



Another restriction which cannot always be expressed by don't
cares in a state table and which is also often encountered in practice C ( O (, 1 D



cares in a state table and which is also often encountered in practice C ( O (, 1 D i d

with asynchronous sequential functions is:



i



R2. The output in an output sequence can change at most once D (D 1, 1 (© 1



(i.e., it does not flash) during any period required for the cir


cuit to proceed from one stable total state to another stable Fig. 3. Statecaretableentrieswherefromrestrictionbeing don'tR2 preventscares. the don't
total state. Moreover, such a change may occur at any time
during the transition. This output sequence may be denoted
as 0(p, ii), cs(P, i2) where p = S(p, i1) and ii and i2 are two cannot violate RI and R2 and which is strictly equivalent to the
different outputs. original state table. For any allowable finite input sequence, both



McCluskey [5] has defined the operation of an asynchronous sequen- tables will generate compatible output sequences provided they
tial function restricted by Rl and R2 as the "normal fundamental start in corresponding states. Once one has obtained this equivalent
mode." Unger [8] has also discussed this restriction. state table, the procedure in references [i ], [2 ], or [3 ] may be applied
An example of a state table that does not satisfy this restriction is to minimize the function. The rules for finding this equivalent state
shown in Fig. 2. Starting in stable state A with input I, and changing table follow. The proof that the tables are indeed equivalent is given
the input to IA, there are two output changes in the corresponding in the Appendix. This result is implicit in heuristic discussions by
output sequence (i.e., 00, 00, 00, 01, 11, 11) before stable state E is McCluskey [6], Unger [8], and others.
reached with input Il. Note that this restriction applies to the entire
output rather than just the output variables. In this case, the output RULES FOR CONSTRUCTING AN EQUIVALENT STATE TABLE
sequence is said to flash although only one output variable changes THAT TAKES ADVANTAGE OF Rl AND R2
at a time. 1) For each state p in the state table P, assign a state <sup>p'</sup> in the
R2 is very restrictive. For example, it implies that there may not equivalent state table P'.
be more than one don't care output in any transition from one stable 2) For each column associated with an input i in the state table
total state to another stable total state which passes through at least P, assign <sup>a</sup> <sup>column</sup> <sup>associated</sup> <sup>with</sup> <sup>the</sup> <sup>same</sup> input <sup>i</sup> <sup>in</sup> <sup>the</sup>
one unstable total state. equivalent state table P.
Whenever R2 is in effect, this restriction should supersede any 3) The next state entries in the equivalent <sup>state</sup> <sup>table</sup> P' are
contradictory information in the state table. Such a contradictory found by using the relationship:
situation occurs in Fig. 3. If the sequential function is initially in
state A and the input changes from either I, or I2 to 13, then the don't N(p', i) = (S(p, i))'.
cares in the output sequence 4s(A, 13) = d, d, d, 1 are not strictly
don't cares. Since the output in state A with an input of or 1 is a 4) The output entries in the equivalent state table P' are found

0,,st(A, I3) must be either 1, 1, 1, 1 orO, 1, 1, 1 orO, 0, 1, 1 or 0, 0, 0,1 by using the relationship:
for restriction R2 to hold.' k(p', <sup>i)</sup> <sup>=</sup> qk(S(P, <sup>i),</sup> <sup>i).</sup>

INCLUDING R1 AND R2 IN THE MINIMIZATION PROCEDURE Example 1

We will not consider a solution to the minimizing problem when An application of these rules to the state table shown in Fig. 4
only R2 is in effect, but will instead consider the more likely situa- results in the equivalent state table shown in Fig. 5. The state
tion of an asynchronous sequential function which is to operate under minimization procedures when applied to the state table in Fig. 5
both Rl and R2. show that states C and D in this table are compatible and may be
Given a state table and the restrictions Rl and R2, it is possible merged together to produce a four-state state table.
to generate an "equivalent" state table which by its very construction

Example 2


' A similar study of the effect of R2 on the other states shows that Fig. 3 should Udrcrancniin,ti ehdmyeeeuetenm
be redrawn with +(A, Ia) d, +(B, Ia) =1, q(C, Ia) =1, and +(D, I,) =1. ber of states in a state table where restrictions Ri and R2 apply and


Authorized licensed use limited to: Peking University. Downloaded on November 29,2026 at 07:21:25 UTC from IEEE Xplore. Restrictions apply.


96 IEEE TRANSACTIONS ON ELECTRONIC COMPUTERS FEBRUARY


*L I1 | I2 I3 3 <4 K 12 3 4


A (,O B,d D,0 d,d A (A,o B,1 D,O d,d


B 1 | B,1 |,d 0C,1 B 1,1 C,0 C,1

C D,0 G,d | ©(,0 (,1 C | A,O G,O 0(CD,0 | (C),1

D A,0 C,d | 0",0 | OD,1 D A,O G,O | ODI,0 | (,1

G .,A O | ®G, |, 0 ®,O G A,O,QO C0,0, O

Fig.[5. State table taking advantage of restrictions R1 and R2;
d         - dontt care equivalent to the state table in Fig. 4.

Fig. 4. State table for an asynchronous sequLential circuit restricted by R 1 and R2.



I I_1_ _ t I2 I3 I4
**1** 2 13 14 22 3314
-~~A .~1 A 0 OA
A | (0),1 | B,1 ®A.,0 | 0dd,1 i(1B, A,1



i(1B,

0dd,1 A,1



B BC,O0,0 O0,1 d,d A,1~ ~ 0d1 ddd A, 1



B BC,O0,0 O0,1 d,d 0d1 ddd A, 1

A,1~ ~ C B, BlB, 1 A~A, d~d,d
C (:), 0 B, 0 A, 0 d,~ d Fig. 7. State table taking advantage of restrictions R1 and R2;



equivalent to the state table in Fig. 5.
Fig. <sup>6.</sup> Example <sup>of</sup> <sup>an</sup> overspecified <sup>state</sup> <sup>table.</sup>



every transition is between pairs of stable states. Such a case is stable states pi, p2, - According <sup>to</sup> <sup>restriction</sup> R2, we must
shown in Fig. 6. Application of the state minimization procedures to apply <sup>ii</sup> <sup>to</sup> Ps <sup>until</sup> P <sup>is</sup> <sup>in</sup> <sup>stable</sup> <sup>state</sup> PI, <sup>then</sup> change ii to i2 <sup>with</sup> Pi
this figure indicates that three states are necessary. On the other still the present state, and apply i2 until P is in stable state P2 with
hand, application of these procedures to the equivalent state table in input i2, <sup>etc.</sup> <sup>In</sup> general, pj=S(pj, ij) <sup>and</sup> p+l =S(p1, ij+l). Thus, <sup>we</sup>
Fig. 7 constructed according to the aforementioned rules shows that pass successively through the following total states (with the cor


two states are sufficient. States B and C in this figure can be merged responding outputs <sup>indicated</sup> below):
together. (PO, <sup>il),</sup> <sup>(*o),</sup> <sup>(Pl,</sup> <sup>il),</sup> (PI, <sup>i2),</sup> (*I), <sup>(p2,</sup> <sup>i2),</sup> <sup>(P2,</sup> <sup>i3),</sup> <sup>(*2),</sup> <sup>(p3,</sup> <sup>i3)</sup>
This reduction is due to the overspecification of the state table in P il), 0 P l P i2), (* i),
Fig. 6 with respect to restriction R2. In particular, the state table O((pP, 1),,( *),PePi(pi,i),22),P(i)3
should have a B, d entry rather than a B, 0 entry for the present ' (P2, i2), 14P2, i3), q$(*2), ¢(p2, i)
state-input combination of C, 12. A second overspecification of a where the general terms are
C, 0 entry rather than a C, d entry for the present state-input com- . .



binations of B, A1 has no effect upon the ability to reduce the state (Pj, i1) (Pi, 4+'), (*j), (Pi, 4+2)
table. O(pi, ij), O(pj, ij+0), 0(*j), 0(Pj+1, ij+0).
Finally, we give a simple corollary, previously proved by Reed [7 In the positions indicated by the asterisks, there may be unstable

Corollary total states. The input in these unstable states is the same as on both
sides of the asterisk.
If all the outputs of the stable total states in an asynchronous hes outpt .i tee
sequentialdon't cares functionand if Rlare andspecifiedR2 areandinif effect,the onlythen don'tthe caresequivalentare output(as Tsit)anhe ofoutputsThein <sup>outputs</sup> the oft thostable states,o <sup>surrounding</sup>



defined above) state table has no don't cares. Consequently, mini- states may be:
mization in this case should be exceptionally simple.



Case 1: Specified and equal, say=o,.
SUMMARY Case 2: Specified and unequal.



We have shown that it is fairly easy to alter the present state Case 3: One specified, the other unspecified.
minimization methods to take account of two common restrictions Case 4: Both unspecified.
for an asynchronous sequential function. In Case 1, the outputs in (pj, i4+i), (*i) must all equal 0, or else

APPENDIX there would be more than one output change, a violation of R2. Thus,

Theorem ~~~~~~~~~~~~~~~wehavecana compatibleeliminate theoutputsequencesequence.q+(pj, i4+,), 4(*j) in this case and still
The state tables P and P' (formed from P using Rules 1 through In Case 2, in order to satisfy R2 there must not be more than one
4) are equivalent. don't care among (pj ±ij), 4(*,). Furthermore, <sup>all</sup> outputs preceding the don't care (or if there is no don't care, then at some point in
Proof the sequence) must be equal to 4(pj, i1) while all the outputs after the



APPENDIX there would be more than one output change, a violation of R2. Thus,



Let us consider what happens when we apply the input sequence don't care must equal ck(Pj+l ijsf). In this case, the elimination of



$i, i2, ***,i to P, starting in stable state Ps and progressing through (pj 4ij), 4(*,) also leaves a compatible output sequence.



Authorized licensed use limited to: Peking University. Downloaded on November 29,2026 at 07:21:25 UTC from IEEE Xplore. Restrictions apply.


1967 SHORT NOTES 97

In Case 3, all the outputs o(p i, +), 0(*j) must equal the one A Modification of Lee's Path Connection Algorithm
which is specified in order to satisfy R2. Again, we may eliminate
o(pi, ij+1), 0(*j) <sup>and</sup> <sup>maintain</sup> compatibility. SHELDON B. AKERS, JR., SENIOR MEMBER, IEEE
In Case 4, there cannot be any unstable states, (*j) and (pj+s), Lee [1 ] has considered the use of a computer to solve path connecagain by R2. So c(pj, i1j+),0(*j) does not exist aid may be eliminated tion problems such as those encountered in the layout of printed
and still we have a compatible sequence. circuit boards. By applying techniques developed for the shortest
Thus, if inpult sequence s,, iv,,' in is applied to P with P start- route problens [2 ]- [4 ] he has shown that sLuch problems as finding the
ing in pO, then the output sequenlce is compatible w-ith shortest path between two points or finding the path which crosses



4)(Pl, il), O(P2, i2), *c/(p}, i1),         - (p, in). the smallest number of other paths may be easily solved. The reader
is referred to this paper [1] for a complete discussion of these algoNow if we apply the same input sequence, i1, s  - to <sup>P'</sup> rithms and the class of problems which they will solve.
(the state table formed from P using Rules 1 to 4) startinig in po', we Here we shall examine only the simplest (and yet potentially the
will pass through states most useful) of these algorithms-that used for finding the shortest



ps', Pt', p2', path between two cells on a rectangular grid containing barriers. A
measure of the elegance of Lee's method is the fact that one simple
because N(pj', ij+,) = (S(pj, i1l±))' by Rule 3. example will suffice to disclose its essential features.
= pi+,, by assumption. Consider the rectangular grid of Fig. 1. Assume that the shaded
cells arefilled and the unshaded cells are empty. Is it possible to find
Thus, P' will pass through the following total states (in this case a path through adjacent empty cells connecting cell A to cell B? (Two
there are no unstable states between the ones shown) wvith the output cells are adjacent if they share a common edge.) Moreover, if there
sequence indicated below: are such paths, which one is shortest, i.e., contains the smallest num


of cells?
(Ps',(Pollii),j1), (Pi',Pill <sup>i]),</sup> i), ((Ps',l', j5)ni), (P(P2',', i2 <sup>i2)</sup> ...ber' ' ' Lee's algorithm proceeds as follows. First a "1" is written in each
l(PO', il), k(Pl', il), O(Pl, i2), O(ps', i2) empty cell adjacent to cell A (Fig. 2). Next a "2" is written in each



where the general termis are empty <sup>cell</sup> adjacent <sup>to</sup> <sup>a</sup> <sup>cell</sup> containing <sup>a</sup> "1" (Fig. 3). Next "3's"
are entered in empty cells adjacent to "2's," etc., etc. Eventually one
(pi', ij), (pi', i1+i), (pj+l" ij+l) of two things must happen. Either the stage will be reached where cell
0(p31, i1), c(p1', i1i), t(P"i+', ij+l). B is still empty and yet no more empty cells can be filled-in which



Now since case no path from A to B exists or, as is the case here (Fig. 4), a
number will be entered into cell B.
(pi', ii) <sup>=</sup> o(S(pi, <sup>i1),</sup> <sup>ij)</sup> by Rule 4 In this latter case the user not only knows that a path exists from
= 'K(pj, ij) by assumption A to B, but he also knows its optimum length-in this case, 13. Now

and all that remains is to trace out the path. This is done by starting at B
and simply proceeding to successively lower numbers until A is

k(P', ij+,) <sup>=</sup> O(S(p, ij+y), ij+,) by Rule 4 reached (Fig. 5). Often there may be a choice as to which "next
= k(Pj+l, ij+0) by assumption lower" cell to select (see the 2-cell in the path of Fig. 5). In this case
any such cell may be selected and the process continued. (XVith
printed circuit boards, for example, a rule for making this selection
O(Pj+±', i1+±) = 0(S(Pj+,, ij+,), ij+,) by Rule 4 might be, <sup>"Don't</sup> change <sup>direction</sup> when not necessary.")
= ¢4(pj+l, i1±,) by assumption The purpose of this note is to suggest a modification of the above
procedure which can result in a considerable saving in the amount of
then the output sequence with input ii, i2 **i starting in state computer memory necessary for its implementation. As described
ps is also above, each cell will, at any given step in the process, be in one of a


. .

O(Pl, il), O(P2, i2) 0(pi, ij), ((p,, i) number of different states. It may be empty; it may be filled; or it

may contain a 1, 2, 3,                           -                           -, or L where L is the maximum length
Thus, we have shown that state tables P and P' (formed from P path which can be expected. Thus the number of bits which must be
using Rules 1 through 4) have compatible output sequences when any stored for each cell is of the order of log (L+2). Typical printed
input sequence sl,, il, is applied to both and P starts in Po circuit boards have a rectangular grid consisting of cells with 50-mil
wThile P' starts in ps'. Similarly, it may be shown that the output se- sides. Paths of up to 8 or 10 inches (i.e., 160 to 200 units) are not
quences are compatible if the initial states are Pk and Pk' where Pk uncommon.
is any state in P and Pk' is the corresponding state in P'. Thus, P Hence, typical storage requirements are often in the neighborand P' are equivalent. hood of seveni or eight bits per cell. WVith boards measurinig 15 or 20
inches on a side, this canl resuLlt in a conisiderable storage problem.
REFERENCES The followFing modificationl reduces this storage requiremnent to two



O(Pl, il), O(P2, i2)



. .




[1] S. Ginsburg, "A technique for the reduction of a given machine to a minimal- TPe cell rgdlesstoftevueofrL.
state machine,' IRE Tranis. onz Electronic Computers, vol. EC-8, pp. 441-449, bisprclreadssfthvluofL

[2] SeptemberM. C. Paull 1959.and S. H. Unger, "Minimizing the number of states in incompletely First, it may be noted that in each of Figs. 1 through 5 any cell

specified sequiential fulnctions," IRE Trans. on Electronic Computers, vol. EC-8, which contains a number, X, has adjacent to it only cells which are
p--p. 356-367, September 1959.
13] A. Grasselli and F. Luccio, "A method for minimizing the number of internal filled or empty or else contain either (X- 1) or (X +-1). It easily folstates in completely specified sequential netwsorks," IEEE Trans. on Electronlic lows from the rules of the procedure that this must always be the
Computers, vol. EC-14, pp. 350-3A66, June 1965.

[41 sequentialM. C. Paull,function"The minimizationofhaving restrictions the numberofon its statesallowrable ofa completelyinput sequences-I," specified 4,case.* This* for factsuccessivesuggestsentriesthat intoinsteadthe ofcells,usinga smlrsequencethe sequence 1, (i.e.,2, 3,

[5] <sup>E.</sup> <sup>J.</sup> McCluskey, "Fundamental mode and pulse mode operations of sequential one involving fewer different symbols) will suffice provided the plredecircuits," Informationz Processing 1962, Proc. IFIP Congress 62, pp. 725-730.
16] 1965, Introductionlpage 199. to the Theory of Switching circuits. Nrew York: McGraw-Hill, cessor of anly symbol in the sequence is differenlt fronm its successor.
17] I. S. Reed, "Some remarks on state reduction of asynchronous circuits by the
Paull-Unger method."n IEEE Trans. on Electronlic Comptuters (Short Note),
vol. EC-14, pp. 262-265, April 1965. Manuscript received July 12, 1966; revised October 27, 1966.

[8] <sup>5.</sup> <sup>H.</sup> <sup>Unger,</sup> "Hazards and delays in asynchronous sequential switching cir- The author is wvith the Electronics Laboratory, General Electric Company,
cults," IRE Trans. on Circuit Theory, vol. CT-6l, pp. 12-25, Marchl 1959. Syracuse, N. Y.



Authorized licensed use limited to: Peking University. Downloaded on November 29,2026 at 07:21:25 UTC from IEEE Xplore. Restrictions apply.




