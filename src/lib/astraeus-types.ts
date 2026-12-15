/**
 * Astraeus CMS TypeScript types for joellithgow
 *
 * Field naming: snake_case (mirrors Python schema)
 * Date fields: ISO 8601 strings — wrap with new Date() before use
 */

/** Astraeus API document metadata fields (prefixed with _ to avoid collisions) */
export interface AstraeusDocumentMeta {
  _id: string;
  _doc_type?: string;
  _published?: boolean;
  _created_at?: string;
  _updated_at?: string;
}

/** Generic wrapper for any Astraeus document — intersection keeps all body fields flat */
export type AstraeusDocument<T> = T & AstraeusDocumentMeta;

export interface BlogImage {
  src: string;
  alt: string;
  type?: 'image' | 'video';
  fallbackSrc?: string;
  poster?: string;
  link?: string;
}

/** A responsive position value, e.g. `{ value: 20, unit: '%' }`. */
export interface PlacementAxis {
  value: number;
  unit: string;
}

/**
 * One breakpoint's placement. Only the axis keys present apply, and
 * top/left vs right/bottom can differ per breakpoint, as in CSS.
 */
export interface PlacementSpec {
  mode: 'static' | 'absolute';
  top?: PlacementAxis;
  left?: PlacementAxis;
  right?: PlacementAxis;
  bottom?: PlacementAxis;
  width?: PlacementAxis;
}

/** One stroke or filled area of a drawing. */
export interface DrawingPath {
  d: string;
  stroke?: string;
  stroke_width?: number;
  fill?: string;
  opacity?: number;
}

/** A hand-drawn shape (astraeus starlette_cms.drawing.Drawing). */
export interface Drawing {
  viewbox: string;
  paths: DrawingPath[];
  symmetry?: 'vertical' | 'horizontal';
}

/** A drawing placed on a page (astraeus starlette_cms.drawing.Doodle). */
export interface Doodle {
  id: string;
  drawing: Drawing;
  z_index?: number;
  placement: {
    base: PlacementSpec;
    overrides?: Record<string, PlacementSpec>;
  };
}

export interface BlogPost {
  slug: string;
  title: string;
  description: string;
  /** ISO 8601 — wrap with new Date() */
  publish_date: string;
  body_markdown?: string;
  excerpt?: string;
  author?: string;
  image?: BlogImage | null;
  tags?: string[] | null;
  /** Slices of the data documents this post shows (cms/slices.py) */
  data?: Slice[] | null;
  doodles?: Doodle[] | null;
  featured?: boolean;
  reading_time?: number | null;
}

// ---------------------------------------------------------------------------
// Slices (cms/slices.py): what a post shows from the data documents.
// Resolved at build time by src/lib/slices.ts.
// ---------------------------------------------------------------------------

export type Slice =
  | { block_type: 'music_range' | 'nature_range' | 'tastes_range'; from_date: string; to_date: string }
  | { block_type: 'music_picks' | 'album_picks' | 'nature_picks' | 'definition_picks' | 'link_picks' | 'taste_picks'; refs: string[] }
  | { block_type: 'links_by_tag'; tags: string[] };

export interface HeroMedia {
  src: string;
  alt: string;
  type: 'image' | 'video';
  fallbackSrc?: string;
  poster?: string;
  caption?: string;
}

export interface LiveLink {
  title: string;
  url: string;
  description?: string;
}

export interface LiveLinks {
  title: string;
  description?: string;
  links: Array<{ title: string; url: string }>;
}

/** Typed block for project body_blocks */
export interface BodyBlock {
  block_type: string;
  [key: string]: unknown;
}

export interface ProjectPage {
  slug: string;
  number: number;
  project_type: string;
  title: string;
  description: string;
  impact?: string;
  technologies?: string[] | null;
  subtitle?: string;
  overview?: string;
  hero_media?: HeroMedia | null;
  duration?: string;
  team?: string;
  role?: string;
  tools?: string;
  live_link?: LiveLink | null;
  live_links?: LiveLinks | null;
  /** ISO 8601 — wrap with new Date() */
  publish_date?: string;
  featured?: boolean;
  tags?: string[] | null;
  body_blocks?: BodyBlock[] | null;
  /** Slug of the experience_entry whose card shows this project as a tile; absent → Selected Work. */
  experience?: string;
  /** The tile in its experience card: the full-width flagship, or a text tile; absent → TILE_SIZE.STANDARD. */
  tile_size?: TileSize;
}

export const TILE_SIZE = {
  FEATURE: 'feature',
  STANDARD: 'standard',
} as const;

export type TileSize = (typeof TILE_SIZE)[keyof typeof TILE_SIZE];

export interface ExperienceEntry {
  slug: string;
  company: string;
  title: string;
  location?: string;
  /** Format: "2017" or "2017-03" */
  start_date: string;
  /** Format: "2017" or "2017-03" — absent means current role */
  end_date?: string;
  employment_type: 'full-time' | 'part-time' | 'contract' | 'student' | 'internship';
  description?: string | null;
  responsibilities?: string[];
  achievements?: string[];
  featured?: boolean;
  show_on_resume?: boolean;
  order?: number;
}

// ---------------------------------------------------------------------------
// Definition / Glossary
// ---------------------------------------------------------------------------

export interface Source {
  type: 'link' | 'citation';
  url?: string;
  title?: string;
  attribution?: string;
  quote?: string;
  description?: string;
}

export interface Definition {
  slug: string;
  term: string;
  /** ISO 8601 */
  publish_date: string;
  /** Markdown — the actual definition */
  definition: string;
  /** Markdown — Joel's personal thoughts/context */
  personal_notes?: string;
  /** Mix of link sources and text citations */
  sources?: Source[] | null;
  tags?: string[] | null;
}

// ---------------------------------------------------------------------------
// Data documents (ADR 026): one per item, shown only through posts' slices
// ---------------------------------------------------------------------------

export interface SpotifyLike {
  title?: string;
  track_id: string;
  track_name: string;
  artist_name?: string;
  album_name?: string;
  album_art_url?: string;
  spotify_url?: string;
  /** ISO 8601 datetime, UTC */
  liked_at: string;
}

/** A saved album (cms/schema.py `spotify_album`). */
export interface SpotifyAlbum {
  title?: string;
  album_id: string;
  album_name: string;
  artist_name?: string;
  /** YYYY-MM-DD, YYYY-MM or YYYY */
  release_date?: string;
  total_tracks?: number | null;
  /** 640px cover */
  cover_url?: string;
  spotify_url?: string;
  /** ISO 8601 datetime, UTC */
  saved_at: string;
}

export interface INatObservation {
  title?: string;
  observation_id?: number;
  uri?: string;
  /** YYYY-MM-DD */
  observed_on: string;
  time_observed_at?: string;
  taxon_name?: string;
  common_name?: string;
  iconic_taxon?: string;
  place_guess?: string;
  lat?: number | null;
  lon?: number | null;
  photo_urls?: string[];
  tags?: string[] | null;
}

/** A taste shape (cms/schema.py `taste_shape`). */
export interface TasteShapeDoc {
  name: string;
  kind: 'wine' | 'beer' | 'food' | 'drink' | 'other';
  /** YYYY-MM-DD */
  tasted_on: string;
  /** One fill and one outline for the whole drawing; open strokes have no fill */
  shape?: Drawing | null;
  /** A media library key or a full URL; shown beside the shape */
  photo?: string | null;
  place?: string | null;
  note?: string | null;
  tags?: string[] | null;
}

export interface LinkDoc {
  title: string;
  url: string;
  description?: string;
  /** YYYY-MM-DD */
  date_added: string;
  tags?: string[] | null;
}
