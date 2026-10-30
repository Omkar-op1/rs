/**
 * src/models/Beneficiary.js — Core beneficiary schema
 * Unified schema supporting:
 *  1. Dashboard & Associate App operations
 *  2. AI Voice Callbot incremental updates & voice assessment data
 *
 * Field alignment with sample beneficiary document:
 *   _id, beneficiaryId, phone_number, phone, status, profile_complete,
 *   raw_transcript, name, age, gender, address, village_district, pincode,
 *   state, taluka, village, district, assignedAssociate, updatedByAssociate,
 *   education, current_livelihood, skills, interests, mobility_constraint,
 *   employment_preference, recommended_trades, recommended_nsqf_courses,
 *   skill_gaps, skillGap, verificationStatus, trainingStatus, trainingProgress,
 *   attendance, followUpStatus, priority, scheme, lastContactDays, callsLogged,
 *   missedSessions, monthlyIncome, createdAt, updatedAt
 */
'use strict';

const mongoose = require('mongoose');
const { Schema } = mongoose;

const beneficiarySchema = new Schema(
  {
    // ── Unique identifiers ──────────────────────────────────────────────────
    beneficiaryId: {
      type:   String,
      index:  true,
      sparse: true,
    },

    // ── Callbot Core Fields ─────────────────────────────────────────────────
    call_id: {
      type:   String,
      unique: true,
      sparse: true,
      index:  true,
    },
    phone_number: {
      type:  String,
      trim:  true,
      index: true,
    },
    call_started_at: {
      type: String,
      trim: true,
    },
    call_ended_at: {
      type: String,
      trim: true,
    },
    status: {
      type:    String,
      default: 'Registered', // also accepts 'in_progress', 'completed', 'In Training', etc.
      index:   true,
    },
    profile_complete: {
      type:    Schema.Types.Mixed, // 0 or 1, or boolean
      default: 0,
    },
    raw_transcript: {
      type: String,
      default: '',
    },

    // ── Beneficiary Personal Details ────────────────────────────────────────
    name: {
      type:    String,
      trim:    true,
      default: 'Unknown Citizen',
    },
    age: {
      type: Schema.Types.Mixed, // accepts number or numeric string from callbot
    },
    gender: {
      type: String,
      trim: true,
      default: 'Other',
    },
    phone: {
      type:  String,
      trim:  true,
      index: true,
    },
    address: {
      type: String,
      trim: true,
    },
    village_district: {
      type: String,
      trim: true,
    },
    location: { type: String, trim: true },
    pincode: {
      type: String,
      trim: true,
      match: /^\d{6}$/,
      index: true,
    },
    state: { type: String, trim: true },
    taluka: { type: String, trim: true },
    village: { type: String, trim: true },
    block:    { type: String, trim: true },
    district: { type: String, trim: true },
    assignedAssociate: {
      type: Schema.Types.ObjectId,
      ref: 'User',
      index: true,
    },
    updatedByAssociate: {
      type: Schema.Types.ObjectId,
      ref: 'User',
    },

    // ── Education & Background ──────────────────────────────────────────────
    education: {
      type: String,
      trim: true,
    },
    background: {
      type: String,
      trim: true,
    },
    language_used: {
      type: String,
      trim: true,
    },
    family_occupation: {
      type: String,
      trim: true,
    },
    current_livelihood: {
      type: String,
      trim: true,
    },

    // ── Skills & Callbot Analysis ───────────────────────────────────────────
    skills: {
      type:    Schema.Types.Mixed, // accepts Array or JSON string
      default: [],
    },
    interests: {
      type:    Schema.Types.Mixed,
      default: [],
    },
    mobility_constraint: {
      type: String,
      trim: true,
    },
    employment_preference: {
      type: String,
      trim: true,
    },
    recommended_trades: {
      type:    Schema.Types.Mixed,
      default: [],
    },
    recommended_nsqf_courses: {
      type:    Schema.Types.Mixed,
      default: [],
    },
    skill_gaps: {
      type:    Schema.Types.Mixed,
      default: [],
    },
    skillGap: {
      type:    [String],
      default: [],
    },
    recommendation_summary: {
      type: String,
      trim: true,
    },

    // ── Dashboard & Training Linkage ────────────────────────────────────────
    verificationStatus: {
      type:    String,
      default: 'Pending',
    },
    trainingStatus: {
      type:    String,
      default: 'Not Started',
    },
    trainingProgress: {
      type:    Number,
      default: 0,
      min:     0,
      max:     100,
    },
    attendance: {
      type:    Number,
      default: 0,
      min:     0,
      max:     100,
    },
    followUpStatus: {
      type:    String,
      default: 'Due',
    },
    priority: {
      type:    String,
      default: 'Normal',
    },
    scheme: {
      type:    String,
      default: 'PM-AJAY',
    },
    course:    { type: String, trim: true },
    courseId:  { type: String, trim: true },
    jobId:     { type: String, trim: true },
    nsqfLevel: { type: Number },

    // ── Engagement Tracking ─────────────────────────────────────────────────
    lastContact:     { type: String },
    lastContactDays: { type: Number, default: 0 },
    callsLogged:     { type: Number, default: 0 },
    alertNote:       { type: String, trim: true },
    missedSessions:  { type: Number, default: 0 },

    // ── Outcomes ────────────────────────────────────────────────────────────
    employmentDetail: { type: String, trim: true },
    monthlyIncome:    { type: Number, default: 0 },
  },
  {
    timestamps: true, // manages createdAt & updatedAt automatically
    strict: false,    // allows any extra callbot attributes without rejecting writes
  }
);

// ─── Pre-Save Normalization Hook ─────────────────────────────────────────────
beneficiarySchema.pre('save', function (next) {
  // Sync phone & phone_number
  if (!this.phone && this.phone_number) this.phone = this.phone_number;
  if (!this.phone_number && this.phone) this.phone_number = this.phone;

  // Sync address & village_district
  if (!this.address && this.village_district) this.address = this.village_district;
  if (!this.village_district && this.address) this.village_district = this.address;

  // Auto extract district if available from village_district (only when district not already set)
  if (!this.district && this.village_district) {
    const parts = this.village_district.split(/[,\-/]/);
    this.district = parts[parts.length - 1].trim();
  }

  // Ensure beneficiaryId is set
  if (!this.beneficiaryId) {
    if (this.call_id) {
      this.beneficiaryId = this.call_id;
    } else {
      this.beneficiaryId = `RS-${Math.floor(1000 + Math.random() * 9000)}`;
    }
  }

  // Normalize JSON string columns if sent as string from SQLite/Python
  const jsonCols = ['skills', 'interests', 'recommended_trades', 'recommended_nsqf_courses', 'skill_gaps'];
  for (const col of jsonCols) {
    if (typeof this[col] === 'string') {
      try {
        this[col] = JSON.parse(this[col]);
      } catch {
        this[col] = [this[col]];
      }
    }
  }

  // Sync skill_gaps with skillGap
  if (Array.isArray(this.skill_gaps) && (!this.skillGap || this.skillGap.length === 0)) {
    this.skillGap = this.skill_gaps;
  } else if (Array.isArray(this.skillGap) && (!this.skill_gaps || this.skill_gaps.length === 0)) {
    this.skill_gaps = this.skillGap;
  }

  // Convert age to number if possible
  if (this.age && typeof this.age === 'string') {
    const parsed = parseInt(this.age, 10);
    if (!isNaN(parsed)) this.age = parsed;
  }

  next();
});

// Full-text search index
beneficiarySchema.index({
  name: 'text',
  phone: 'text',
  phone_number: 'text',
  location: 'text',
  district: 'text',
  village_district: 'text',
  call_id: 'text',
});

module.exports = mongoose.model('Beneficiary', beneficiarySchema);
