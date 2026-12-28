# Acquisition et OCR des PDF numérisés

Dans l’import de documents, **Caméra** ouvre un aperçu après autorisation
explicite. L’utilisateur peut reprendre, pivoter, réordonner ou retirer des
pages, puis préparer le fichier avant de l’importer. Une page produit un
PNG, plusieurs pages un PDF. Les captures conservent la résolution fournie
par la caméra ; le navigateur peut négocier une résolution différente de
celle demandée. Les rotations remappent les pixels sans rééchantillonnage.

**Fichier issu d’un scanner** importe un PDF, PNG ou JPEG enregistré par le
logiciel du scanner. Il ne pilote ni le scanner ni ses paramètres. La
caméra requiert HTTPS ou localhost, un appareil compatible et la permission
du navigateur. WIA et TWAIN ne sont pas intégrés.

Les acquisitions utilisent l’import authentifié habituel (`POST
/documents/upload`), GridFS, les versions et la file d’analyse existants.
Le fichier confirmé devient l’original ; les lectures OCR ne le modifient
pas. Les règles de complétude, de correction, de validation humaine et de
traçabilité restent celles de tout document importé.

## Budget de traitement

| Limite | Valeur |
| --- | --- |
| Capture caméra | 8 pages, 4 000 px par côté et 10 mégapixels par page |
| Fichier confirmé et somme des captures | 20 Mio chacun ; retirer des pages si nécessaire |
| PDF en entrée | 20 Mio, 100 pages au total, dont 12 au plus à lire par OCR |
| Rendu PDF | 220 dpi, 4 200 px par côté, 12 mégapixels par page, 80 mégapixels cumulés |
| OCR et délai global | 10 s par appel OCR ; 75 s pour l’ensemble du traitement PDF |
| Mémoire du processus | 768 Mio d’espace d’adressage par processus sous Linux ; 768 Mio pour le job sous Windows |

Ces plafonds bornent le coût du décodage et gardent les captures
multipages dans le budget OCR, sans réduire discrètement la résolution
des photos. Le rendu se fait page par page. Les dimensions sont contrôlées
avant l’allocation du bitmap, et les allocations internes au parseur ou au
décodeur restent soumises à la limite du processus. La protection de
ressources n’est pas une isolation complète du système de fichiers.

Une page avec du texte natif conserve ce texte ; une page sans texte est
rastérisée puis traitée par le prétraitement et Tesseract existants.
L’ordre du PDF est conservé. Une page qui contient à la fois du texte
natif et une image n’est pas relue par OCR : le texte uniquement présent
dans l’image peut donc ne pas être extrait. Tesseract préfère `fra+eng`,
avec le repli linguistique déjà présent si une langue n’est pas installée.
Une page sans texte après OCR est signalée comme incomplètement lue.
Un dépassement, un mot de passe, un PDF illisible ou un délai expiré
produit un échec explicite qui suit la relance habituelle. Aucun dépassement
de pages n’est présenté comme une lecture complète. La limite existante
de 200 000 caractères est toujours signalée dans le résultat.

## Dépendances locales

- **jsPDF 4.2.1** (MIT), empaqueté localement et chargé à la demande pour
  générer le PDF à partir des PNG, sans CDN ni service externe.
- **pypdfium2 5.16.1** (bindings Apache-2.0/BSD-3-Clause, PDFium BSD et
  notices associées) fournit le rendu local. Les images backend installent
  cette dépendance depuis `pyproject.toml`. Le traitement gère le délai et
  l’arrêt des processus enfants via un groupe de processus POSIX ou un
  Job Object Windows. Tesseract et ses données `fra` et `eng` restent requis.
- **pdfjs-dist 6.5.438** (Apache-2.0), empaqueté localement avec son worker,
  sans CDN, pour l’aperçu PDF borné décrit ci-dessous.

## Aperçu sécurisé des documents

L’aperçu (`GET /documents/{id}/versions/{version}/preview`) réutilise les
contrôles d’accès du téléchargement : authentification, droits
`documents:read`, propriété pour les non-administrateurs, document supprimé
refusé avec 404 (y compris pour un administrateur) et version vérifiée comme
appartenant au document demandé. Seuls PDF, PNG et JPEG sont acceptés, après
validation de la signature réelle du contenu (et non de la seule extension ou
du type déclaré) ; tout écart produit un 415. Les octets GridFS sont transmis
inchangés. La réponse porte `Cache-Control: private, no-store`,
`X-Content-Type-Options: nosniff`, une disposition `inline` et une politique
`default-src 'none'; sandbox`. Le téléchargement existant,
`attachment`, est inchangé. Aucun jeton n’est placé dans l’URL et aucune URL
GridFS publique n’est exposée.

Côté navigateur, l’aperçu est récupéré avec l’en-tête `Authorization`
habituel puis affiché depuis une URL d’objet révoquée à chaque changement.
Les PDF sont rendus par PDF.js : page courante uniquement, navigation par
page, zoom et ajustement à la largeur, rotations de 90°, annotations
désactivées, XFA désactivé, images bornées à 16 777 216 pixels et canvas
limité à 4 096 px par côté (DPR ≤ 2) ; les rendus obsolètes sont annulés et le
document PDF est détruit au changement de document ou de version. Les PNG et
JPEG utilisent un lecteur d’image du navigateur (zoom, ajustement, rotation,
réinitialisation). Les rotations et zooms ne modifient jamais l’original
stocké. Les formats non prévisualisables retombent sur le téléchargement
authentifié.

## Revue intégrée et versions

Depuis Documents comme depuis le Centre IA, la revue présente à gauche
l’original de la version sélectionnée et à droite le cycle de vie, la
catégorie courante et prédite, le fournisseur et le modèle d’analyse, le
résumé généré, le texte OCR, les métadonnées courantes et suggérées, les
preuves textuelles et provenances, les désaccords d’IA, les champs
obligatoires manquants, les décisions par champ, les corrections manuelles,
la vérification et la validation définitive existantes. La disposition est
partagée sur bureau et tablette, puis empilée sur mobile.

Une version historique n’affiche que l’original sélectionné, avec un
avertissement explicite et une action de retour à la version courante. Aucun
résultat d’IA de la version courante n’y est présenté comme résultat
historique, et aucune correction ou validation n’y est possible : il n’y a
ni restauration automatique ni résultat d’analyse historique. Le retour à la
version courante n’altère ni le fichier courant ni les corrections non
enregistrées. Les protections existantes restent en vigueur : révision de
métadonnées (CAS), identifiant d’exécution d’analyse, barrière de révision de
catégorie, permissions, conflits 409 et historique.

## Exigences de navigateur et de matériel

- Caméra : contexte sécurisé (HTTPS ou `localhost`), `getUserMedia`
  disponible, permission explicite de l’utilisateur ; les pistes sont
  arrêtées à la fermeture, à l’annulation, à la navigation et au
  démontage. Sans caméra compatible, l’import de fichier reste disponible.
- Scanner physique : le contrôle direct WIA/TWAIN n’est **pas** implémenté.
  Seuls les fichiers PDF/PNG/JPEG produits par le logiciel du scanner sont
  importés, via le même parcours authentifié que les autres documents.
- Aperçu : navigateur récent avec canvas et worker WebAssembly/JS pour
  PDF.js ; sinon, téléchargement du fichier original.

## Limites connues

- Les documents historiques n’ont pas de résultats d’analyse propres ; seuls
  les résultats de la version courante existent.
- Les preuves d’IA sont textuelles : aucune coordonnée ni boîte englobante
  dans la page n’est inventée ou affichée.
- Une page PDF contenant déjà du texte natif n’est pas relue par OCR, même si
  une image de la même page contient du texte supplémentaire.
- La caméra a été vérifiée avec un flux synthétique de navigateur et les
  dispositions mobile/tablette par simulation de viewport ; aucun scanner
  physique n’a été utilisé.
- Les dépassements de budget ou les délais produisent un échec explicite
  relançable par le parcours habituel, jamais une lecture complète simulée.
