import { getNews } from "./news.js";

const news = await getNews();

console.log(JSON.stringify(news, null, 2));
