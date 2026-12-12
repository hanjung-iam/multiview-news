// 對應後端 backend/app/api/schemas.py

export type Source = {
  id: number;
  name: string;
  language: "zh" | "en";
  region: "TW" | "INTL";
  homepage: string | null;
};

export type AiStatus = "pending" | "processing" | "done" | "failed" | "skipped";

export type ArticleCard = {
  id: string;
  title: string;
  description: string | null;
  ai_summary: string | null;
  url: string;
  image_url: string | null;
  language: "zh" | "en";
  category: string | null;
  published_at: string;
  ai_status: AiStatus;
  source: Source;
  similarity: number | null;
};

export type Entity = {
  name: string;
  type: "person" | "organization" | "location" | "event" | "other";
};

export type ArticleDetail = ArticleCard & {
  author: string | null;
  ai_key_points: string[] | null;
  ai_keywords: string[] | null;
  entities: Entity[];
};

export type ArticleList = {
  items: ArticleCard[];
  total: number;
  offset: number;
  limit: number;
};

export type SearchResult = {
  query: string;
  mode: string;
  items: ArticleCard[];
};

// 多方比較（POST/GET /api/articles/{id}/compare）
export type ComparedArticle = {
  n: number;
  id: string;
  title: string;
  source: string;
  url: string;
  language: string;
  published_at: string;
};
export type Statement = { text: string; sources: number[] };
export type Difference = { aspect: string; positions: { source: number; text: string }[] };
export type Comparison = {
  article_id: string;
  created_at: string;
  model: string;
  articles: ComparedArticle[];
  result: {
    event: string;
    excluded: number[];
    common_facts: Statement[];
    differences: Difference[];
    conflicts: Difference[];
    unique_points: Statement[];
    note: string;
  };
};
