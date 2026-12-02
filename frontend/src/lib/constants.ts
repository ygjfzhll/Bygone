export const CATEGORY_LABELS: Record<string, string> = {
  birth: '出生',
  growth: '成长',
  kindergarten: '幼儿园',
  school: '上学',
  university: '大学',
  study: '学习',
  friendship: '交友',
  work: '工作',
  family: '家庭',
  marriage: '结婚',
  child: '生子',
  parting: '离别',
  death: '生命终点',
  other: '其他'
}

export const EMOTION_LABELS: Record<string, string> = {
  joy: '喜',
  anger: '怒',
  sorrow: '哀',
  delight: '乐',
  mixed: '五味杂陈',
  calm: '平静'
}

export const CONFIDENCE_LABELS: Record<string, string> = {
  exif: 'EXIF 真实时间',
  inferred: '文件修改时间推测',
  unknown: '未知时间'
}

export const TYPE_ORDER: Record<string, number> = {
  birth: 0,
  milestone: 1,
  event: 2,
  memory: 3,
  death: 4
}

export const EVENT_CATEGORIES: { value: string; label: string }[] = [
  { value: 'birth', label: '出生' },
  { value: 'growth', label: '成长' },
  { value: 'school', label: '上学' },
  { value: 'study', label: '学习' },
  { value: 'friendship', label: '交友' },
  { value: 'work', label: '工作' },
  { value: 'marriage', label: '结婚' },
  { value: 'child', label: '生子' },
  { value: 'family', label: '家庭' },
  { value: 'parting', label: '离别' },
  { value: 'death', label: '生命终点' },
  { value: 'other', label: '其他' }
]

export const EMOTION_OPTIONS: { value: string; label: string }[] = [
  { value: 'unspecified', label: '心情（可不填）' },
  { value: 'joy', label: '喜' },
  { value: 'anger', label: '怒' },
  { value: 'sorrow', label: '哀' },
  { value: 'delight', label: '乐' },
  { value: 'mixed', label: '五味杂陈' },
  { value: 'calm', label: '平静' }
]

export const MILESTONE_CATEGORIES: { value: string; label: string }[] = [
  { value: 'birth', label: '出生/童年' },
  { value: 'kindergarten', label: '幼儿园' },
  { value: 'school', label: '小学/中学' },
  { value: 'university', label: '大学/高等教育' },
  { value: 'work', label: '工作/职业生涯' },
  { value: 'family', label: '结婚/成家/生子' },
  { value: 'other', label: '其他人生节点' }
]

export const RELATION_TYPES = ['发小', '同学', '朋友', '同事', '家人', '其他']
